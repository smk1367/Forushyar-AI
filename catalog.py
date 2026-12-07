"""Seed only absent Lotus products from the snapshot price file; never invent stock."""
import asyncio
import os
import re
from decimal import Decimal
from pathlib import Path
from sqlalchemy import select
from app.db.session import SessionLocal
from app.models.product import Product
from app.models.product_price import ProductPrice

DIGITS = str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789')

def parse(text):
    rows = []
    for line in text.translate(DIGITS).splitlines():
        line = ' '.join(line.replace('،', '').replace(',', '').replace('٬', '').split())
        m = re.fullmatch(r'(9|13) ستون (\d+) گرم (\d+) تومان', line)
        if m:
            col, weight, price = m.groups()
            rows.append((f'LOTUS-{col}-{weight}', f'رابیتس لوتوس {col} ستون {weight} گرم', int(price)))
        elif re.fullmatch(r'سیم رابیتس بندی فیلارک \d+ تومان', line):
            rows.append(('LOTUS-FILARC', 'سیم رابیتس بندی فیلارک', int(re.search(r'\d+', line).group())))
    if not rows or len({r[0] for r in rows}) != len(rows):
        raise ValueError('No valid price rows, or duplicate SKUs; no changes made')
    return rows

async def main():
    # Input is passed from the copied, private snapshot directory via stdin.
    import sys
    rows = parse(sys.stdin.read())
    async with SessionLocal() as session:
        if len(sys.argv)>1 and sys.argv[1]=='sync':
            # Refuse to publish a partial or ambiguous catalog. No DB writes.
            lines=['لیست قیمت رابیتس لوتوس — تومان']
            for sku, name, _ in rows:
                product = await session.scalar(select(Product).where(Product.sku==sku,Product.is_active.is_(True)))
                if product is None:
                    raise RuntimeError(f'Missing active product: {sku}')
                price = await session.scalar(select(ProductPrice).where(ProductPrice.product_id==product.id,ProductPrice.is_active.is_(True)))
                if price is None or price.currency_code != 'IRT' or price.amount < 0 or price.amount != price.amount.to_integral_value():
                    raise RuntimeError(f'Missing or invalid Toman price: {sku}')
                if sku=='LOTUS-FILARC':
                    label='سیم رابیتس بندی فیلارک'
                else:
                    _,col,weight=sku.split('-')
                    label=f'{col} ستون {weight} گرم'
                lines.append(f'{label} {int(price.amount)} تومان')
            print('\n'.join(lines))
            return
        added = 0
        for sku, name, amount in rows:
            product = await session.scalar(select(Product).where(Product.sku == sku))
            if product is not None:
                continue
            product = Product(sku=sku, name=name, unit='عدد', is_active=True)
            session.add(product)
            await session.flush()
            session.add(ProductPrice(product_id=product.id, amount=Decimal(amount), currency_code='IRT', source='VOICE_SNAPSHOT', is_active=True))
            added += 1
        await session.commit()
        print(f'New catalog products: {added}; existing prices and inventory unchanged.')

if __name__ == '__main__':
    asyncio.run(main())
