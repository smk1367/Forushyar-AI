import json
import unittest
from decimal import Decimal
from unittest.mock import AsyncMock

from lotus_live.commerce import selector,details,Commerce
from lotus_live.voice import Dispatcher,config,path

ROW = dict(sku="R880",name="رابیتس ۸۸۰",amount=Decimal("2550000.00"),
           currency_code="IRR",available=Decimal("500"),unit="برگ")
ARGS = dict(product="۸۸۰",quantity=500)


class TestLive(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.cache = AsyncMock()
        self.query = AsyncMock(return_value=[ROW])
        self.biz = Commerce(self.cache,self.query,"staff")

    def test_select(self):
        self.assertIn("1020",selector("۱۰۲۰")["pattern"])
        self.assertEqual(selector("sku:R-1")["sku"],"R-1")
        for value in ("*","880|990","",None, 880):
            with self.assertRaises(ValueError):
                selector(value)

    def test_amount(self):
        self.assertEqual(Decimal(details([ROW],500)["total_toman"]),127500000)
        self.assertEqual(Decimal(details([dict(ROW,currency_code="IRT")],1)["unit_toman"]),2550000)

    def test_ambiguity(self):
        self.assertEqual(details([ROW,ROW],1)["status"],"clarify")
        self.assertEqual(details([],1)["status"],"no_match")

    def test_currency(self):
        for row in (dict(ROW,currency_code="USD"),dict(ROW,amount=None)):
            self.assertNotIn("unit_toman",details([row],1))

    async def test_stock(self):
        for stock in (None,0,499):
            self.query.return_value = [dict(ROW,available=stock)]
            result = await self.biz.execute("draft",dict(ARGS,confirmed=True))
            self.assertEqual(result["status"],"stock_not_confirmed")
        self.cache.set.assert_not_called()

    async def test_confirmation(self):
        self.assertEqual((await self.biz.execute("draft",ARGS))["status"],"need_confirmation")
        self.query.assert_not_called()

    async def test_dedup(self):
        a,b = [await self.biz.execute("draft",dict(ARGS,confirmed=True)) for _ in range(2)]
        self.assertEqual(a["code"],b["code"])
        self.cache.set.assert_awaited_once()

    async def test_no_access(self):
        for name,args in [("customer",{}),("handoff",{}),("lookup",dict(ARGS,quantity=True)),
                          ("lookup",dict(ARGS,quantity=-1)),("lookup",dict(ARGS,price=10))]:
            with self.assertRaises(ValueError):
                await self.biz.execute(name,args)

    async def test_refer_once(self):
        self.biz.transfer = AsyncMock()
        for _ in range(2):
            await self.biz.execute("handoff",{})
        self.biz.transfer.assert_awaited_once()

    def test_scope(self):
        self.assertEqual(len(config()["delegation"]["responses"]["tools"]),2)
        with self.assertRaises(ValueError):
            path("../evil")

    async def test_events(self):
        send = AsyncMock()
        dispatcher = Dispatcher(self.biz)
        async def event(kind,**extra):
            await dispatcher.handle(dict(type="response.event",delegation_id="d",
                                         event=dict(type="response."+kind,**extra)),send)
        for _ in range(2):
            for cid in ("one","two"):
                await event("output_item.done",item=dict(type="function_call",name="lookup",
                            call_id=cid,arguments=json.dumps(ARGS)))
            await event("completed")
        self.assertEqual([json.loads(c.args[0])["type"] for c in send.await_args_list],
                         ["response.item.create","response.item.create","response.create"])
        self.assertEqual(self.query.await_count,2)

    async def test_cancel(self):
        send = AsyncMock()
        d = Dispatcher(self.biz)
        for event in [dict(type="response.output_item.done",item=dict(type="function_call",call_id="c",
                      name="draft",arguments=json.dumps(dict(ARGS,confirmed=True)))),
                      dict(type="response.cancelled"),dict(type="response.completed")]:
            await d.handle(dict(type="response.event",delegation_id="x",event=event),send)
        send.assert_not_called()
        self.cache.set.assert_not_called()


if __name__=="__main__":
    unittest.main()
