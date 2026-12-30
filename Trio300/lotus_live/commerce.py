"""One price and inventory snapshot per lookup. Never create an order."""
import json
import re
import secrets
from decimal import Decimal

CATALOG = """
WITH matches AS (
 SELECT id, sku, name, unit FROM products
 WHERE is_active AND (
   (:sku <> '' AND sku = :sku) OR
   (:sku = '' AND (:wire OR name LIKE '%رابیتس%' OR name LIKE '%رابيتس%') AND translate(name, '۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789')
    ~ :pattern))
 ORDER BY sku LIMIT 9
)
SELECT m.sku,m.name,m.unit,p.amount,p.currency_code,
 (SELECT SUM(GREATEST(b.on_hand-b.reserved,0))
  FROM inventory_balances b JOIN warehouses w ON w.id=b.warehouse_id
  WHERE w.is_active AND b.product_id=m.id) AS available
FROM matches m LEFT JOIN product_prices p ON p.product_id=m.id
 AND p.is_active AND p.effective_from <= CURRENT_TIMESTAMP
 AND (p.effective_to IS NULL OR p.effective_to > CURRENT_TIMESTAMP)
ORDER BY m.sku
"""

def selector(term):
    if type(term) is int:
        term = str(term)
    if not isinstance(term, str) or not 1 <= len(term.strip()) <= 80:
        raise ValueError()
    term = term.strip()
    if term.startswith("sku:") and term[4:].strip():
        return dict(wire=False,sku=term[4:].strip(), pattern="^$")
    term = term.replace("ي","ی").replace("ك","ک")
    term = " ".join(term.replace("‌"," ").split())
    matched = re.fullmatch(r"(?:رابیتس )?(?:[۹9۱1][۳3]? ستون )?(\d{3,4})(?:\s*گرم(?:ی)?)?", term)
    if matched:
        term = matched[1]
    if term.isdecimal():
        term = str(int(term))
        if not 100 <= int(term) <= 5000:
            raise ValueError()
        return dict(wire=False,sku="", pattern=f"(^|[^0-9]){term}([^0-9]|$)")
    if term in ("سیم", "فیلارک"):
        return dict(wire=True,sku="", pattern="ف[یي]لارک")
    raise ValueError()


def details(rows, quantity):
    if not rows:
        return {"status":"no_match"}
    if len(rows) != 1:
        return {"status":"clarify", "choices":[dict(sku=r["sku"], name=r["name"]) for r in rows[:8]]}
    r = rows[0]
    stock = r["available"]
    result = dict(name=r["name"], sku=r["sku"], unit=r["unit"], quantity=quantity,
                  available=None if stock is None else format(stock,'f'),
                  enough=None if stock is None else stock >= quantity)
    if r["amount"] is None or r["amount"] <= 0 or r["currency_code"] not in ("IRT","IRR"):
        return dict(result,status="price_unavailable")
    price = Decimal(r["amount"]) / (10 if r["currency_code"] == "IRR" else 1)
    return dict(result,status="ok",unit_toman=format(price,"f"),total_toman=format(price*quantity,"f"))


def schema(name, description, fields):
    return dict(type="function", name=name, description=description, strict=True,
                parameters=dict(type="object",properties=fields,required=list(fields),additionalProperties=False))


def functions(phone, customer, target):
    fields = {"product":{"type":"string","description":"وزن به گرم فقط عدد، یا فیلارک، یا sku: به همراه کد دقیق"},
              "quantity":{"type":"integer","description":"تعداد در واحد کالا، برای قیمت واحد ۱"}}
    tools = [schema("lookup","قیمت و موجودی قابل فروش و مبلغ کل",fields),
             schema("draft","فقط با درخواست پیش‌فاکتور و تأیید کالا و تعداد. پیش‌نویس تک‌قلم.",
                    dict(fields,confirmed={"type":"boolean"}))]
    if customer:
        tools.append(schema("customer","نام مشتری انتخاب شده توسط کارمند",{}))
    if phone and target:
        tools.append(schema("handoff","فقط به درخواست صریح تماس گیرنده برای اپراتور",{}))
    return tools


class Commerce:
    def __init__(self, cache, query, owner, transfer=None, customer=None):
        self.cache, self.query, self.owner = cache, query, owner
        self.transfer, self.customer = transfer, customer
        self.drafts = {}
        self.sent = False

    async def execute(self, name, args):
        if not isinstance(args,dict):
            raise ValueError()
        if name == "handoff" and not args and self.transfer:
            if not self.sent:
                self.sent = True
                await self.transfer()
                return {"status":"refer_requested"}
            return {"status":"already_attempted"}
        if name == "customer" and not args and self.customer:
            return {"name":self.customer["name"]}
        if name not in ("lookup","draft"):
            raise ValueError()
        required = {"product","quantity"}
        if name == "draft":
            required.add("confirmed")
            if args.get("confirmed") is not True:
                return {"status":"need_confirmation"}
        qty = args.get("quantity")
        if isinstance(qty,str) and qty.isdecimal() and len(qty)<=7:
            qty=int(qty)
        if set(args) != required or type(qty) is not int or not 1 <= qty <= 1000000:
            raise ValueError()
        data = details(await self.query(selector(args["product"])),qty)
        if name == "lookup" or data["status"] != "ok":
            return data
        if data["enough"] is not True:
            return dict(data,status="stock_not_confirmed")
        key = (data["sku"],qty,data["unit_toman"])
        if key not in self.drafts:
            for _ in range(4):
                code = str(secrets.randbelow(90000000)+10000000)
                record = dict(data,owner=self.owner,customer=self.customer,code=code,status="draft")
                if await self.cache.set("lotus:draft:"+code,json.dumps(record),nx=True,ex=86400):
                    self.drafts[key] = code
                    break
            else:
                raise RuntimeError("draft collision")
        return dict(data,status="draft",code=self.drafts[key],valid_hours=24)
