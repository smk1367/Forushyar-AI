import re as _lotus_re
_LNUM = dict(zip('صفر یک دو سه چهار پنج شش هفت هشت نه ده یازده دوازده سیزده چهارده پانزده شانزده هفده هجده نوزده بیست سی چهل پنجاه شصت هفتاد هشتاد نود صد دویست سیصد چهارصد پانصد ششصد هفتصد هشتصد نهصد هزار'.split(), [*range(20), 20, 30, 40, 50, 60, 70, 80, 90, 100, 200, 300, 400, 500, 600, 700, 800, 900, 1000]))

_LNUM['یه'] = 1

_LNUM['یکصد'] = 100

_LNUM['پونصد'] = 500

_LNUM['شیش'] = 6

def _lotus_norm(s):
    return str(s).translate(str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يك', '01234567890123456789یک')).replace('\u200c', ' ').replace('٫', '.').replace('٬', '').strip().lower()

def _lotus_numbers(s):
    s = _lotus_norm(s)
    w = '(?:' + '|'.join(sorted(_LNUM, key=len, reverse=True)) + ')'

    def convert(m):
        total = 0
        n = 0
        for t in _lotus_re.findall(w, m.group()):
            v = _LNUM[t]
            if v == 1000:
                total += max(1, n) * 1000
                n = 0
            else:
                n += v
        return str(total + n)
    return _lotus_re.sub('(?<!\\w)' + w + '(?:\\s+و\\s+' + w + ')*(?!\\w)', convert, s)

def _lotus_has(s, pattern):
    return bool(_lotus_re.search(pattern, s))

def _lotus_parse_prices(raw):
    import re
    table = str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يك،٬', '01234567890123456789یک,,')
    rows = {}
    wire = None
    amount = '(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)'
    for line in str(raw).translate(table).splitlines():
        line = re.sub('[\\u200e\\u200f\\u061c\\u202a-\\u202e\\u2066-\\u2069\\ufeff\\ufe0f\\ufe0e]', '', line)
        line = line.replace('\u200c', ' ')
        line = re.sub('^\\s*[✔✓☑✅•●*\\-]+\\s*', '', line)
        line = re.sub('\\s+', ' ', line).strip()
        product = re.fullmatch('([0-9]+)\\s*ستون\\s*([0-9]+)\\s*گرم(?:ی)?\\s+(' + amount + ')\\s*تومان', line)
        if product:
            col, weight = (int(product[1]), int(product[2]))
            price = int(product[3].replace(',', ''))
            key = (col, weight)
            if min(col, weight, price) <= 0 or (key in rows and rows[key] != price):
                return ([], None)
            rows[key] = price
            continue
        w = re.fullmatch('سیم\\s+رابیتس\\s*بندی\\s+فیلارک\\s+(' + amount + ')\\s*تومان', line)
        if w:
            value = int(w[1].replace(',', ''))
            if value <= 0 or (wire is not None and wire != value):
                return ([], None)
            wire = value
            continue
        if re.match('^[0-9]+\\s*ستون\\b', line) or re.match('^سیم\\s+رابیتس\\s*بندی\\s+فیلارک\\b', line):
            return ([], None)
    return ([(c, w, p) for (c, w), p in rows.items()], wire)

def _lotus_qty(s):
    m = _lotus_re.search('\\b(\\d+)\\s*(?:تا\\s*)?(?:برگه?|عدد)\\b', s)
    return int(m[1]) if m else None

def _lotus_weights(s):
    s = _lotus_re.sub('\\b\\d+\\s*(?:تا\\s*)?(?:برگه?|عدد|ستون|بندیل|بسته)\\b', ' ', s)
    found = []
    for m in _lotus_re.finditer('\\b(\\d+(?:\\.\\d+)?)\\s*(کیلو(?:گرم)?(?:ی)?|گرم(?:ی)?)\\b', s):
        from decimal import Decimal
        v = Decimal(m[1]) * (1000 if m[2].startswith('کیلو') else 1)
        if v == int(v) and 0 < int(v) <= 10000:
            found.append(int(v))
    s = _lotus_re.sub('\\b\\d+(?:\\.\\d+)?\\s*(?:کیلو(?:گرم)?(?:ی)?|گرم(?:ی)?)\\b', ' ', s)
    found.extend((int(v) for v in _lotus_re.findall('\\b\\d{3,4}\\b', s)))
    return list(dict.fromkeys(found))

_LNUM.update({'شیشصد': 600, 'شیشسد': 600, 'ششسد': 600, 'شیستد': 600, 'شیصد': 600, 'پنجصد': 500, 'پونصد': 500, 'هفصد': 700, 'هشصد': 800, 'هشتسد': 800, 'یه': 1})

def _lotus_numbers(s):
    s = _lotus_norm(s)
    s = _lotus_re.sub('\\b(?:رابیست|رابیس|راویس|رابیت)\\b', 'رابیتس', s)
    s = _lotus_re.sub('\\b(ششصد|ششسد|شیستد|شیشصد|شیشسد|شیصد)\\s+و\\s+پنجه\\b', '\\1 و پنجاه', s)
    s = _lotus_re.sub('\\b(برگ|برگه)(?:ش|و|شو|ها|هاش)\\b', '\\1', s)
    s = _lotus_re.sub('\\b(گرمی|گرم|کیلویی|کیلوگرمی)(?:ش|و|شو)\\b', '\\1', s)
    w = '(?:' + '|'.join(sorted(_LNUM, key=len, reverse=True)) + ')'

    def convert(m):
        total = 0
        n = 0
        for t in _lotus_re.findall(w, m.group()):
            v = _LNUM[t]
            if v == 1000:
                total += max(1, n) * 1000
                n = 0
            else:
                n += v
        return str(total + n)
    s = _lotus_re.sub('(?<!\\w)' + w + '(?:\\s+و\\s+' + w + ')*(?!\\w)', convert, s)

    def mixed(m):
        from decimal import Decimal
        kg = Decimal(m[1])
        g = Decimal(m[2])
        if kg == int(kg) and 0 <= g < 1000 and (g == int(g)):
            return str(int(kg) * 1000 + int(g)) + ' گرم'
        return m.group(0)
    s = _lotus_re.sub('\\b(\\d+)\\s*کیلو(?:گرم)?(?:ی)?\\s*(?:و\\s*)?(\\d{1,3})\\b(?!\\s*(?:تا\\b|برگه?\\b|عدد\\b|ستون\\b|بسته\\b|بندیل\\b))(?:\\s*گرم(?:ی)?\\b)?', mixed, s)
    s = _lotus_re.sub('\\b(\\d+)\\s*کیلو(?:گرم)?(?:ی)?\\s*(?:و\\s*)?نیم\\b', lambda m: str(int(m[1]) * 1000 + 500) + ' گرم', s)
    return s

def _lotus_qty(s):
    m = _lotus_re.search('\\b(\\d+)\\s*(?:تا\\s*)?(?:برگه?|عدد)(?:ش|و|شو|ها|هاش)?\\b', s)
    return int(m[1]) if m and 0 < int(m[1]) <= 10000000 else None

def _lotus_weights(s):
    s = _lotus_re.sub('\\b\\d+\\s*(?:تا\\s*)?(?:برگه?|عدد|ستون|بندیل|بسته|متر(?:مربع)?|تومان|تومن|ریال)(?:ش|و|شو|ها|هاش)?\\b', ' ', s)
    found = []
    from decimal import Decimal
    pat = '\\b(\\d+(?:\\.\\d+)?)\\s*(کیلو(?:گرم)?(?:ی)?|گرم(?:ی)?)\\b'
    for m in _lotus_re.finditer(pat, s):
        v = Decimal(m[1]) * (1000 if m[2].startswith('کیلو') else 1)
        if v == int(v) and 0 < int(v) <= 10000:
            found.append(int(v))
    s = _lotus_re.sub(pat, ' ', s)
    found.extend((int(v) for v in _lotus_re.findall('\\b\\d{3,4}\\b', s)))
    return list(dict.fromkeys(found))
