"""Daily Bale report. Inputs contain branch totals in rials, never customer data."""
from collections import Counter
from fractions import Fraction

FA = str.maketrans("0123456789,", "۰۱۲۳۴۵۶۷۸۹٬")
MIN_HISTORY = 3


def rounded(value, divisor):
    return (2 * value + divisor) // (2 * divisor)


def money(rials):
    return f"{rounded(rials, 1_000_000):,} میلیون ریال"


def ranks(amounts):
    """Competition ranking: equal amounts share a rank, including fifth place."""
    result = {}
    last = None
    for i, key in enumerate(sorted(amounts, key=amounts.get, reverse=True), 1):
        if amounts[key] != last:
            last, rank = amounts[key], i
        result[key] = rank
    return result


def leaders(amounts):
    best = max(amounts.values(), default=0)
    return {k for k, v in amounts.items() if v == best > 0}


def top_five(amounts):
    return [k for k, r in ranks(amounts).items() if r <= 5 and amounts[k] > 0]


def insights(names, days, totals, staff):
    """Build eligible headlines only. Missing days are not reported zeroes."""
    today = days[-1]
    current = totals[today]
    if not current:
        return []
    before = days[:-1]
    prior = [d for d in before if d[:7] == today[:7] and totals[d]]
    total = sum(current.values())
    candidates = []

    def add(kind, text, keys=()):
        candidates.append((kind, frozenset(keys), text))

    def winner(kind, values, caption):
        keys = leaders(values)
        if len(keys) == 1:
            k = next(iter(keys))
            add(kind, caption(names[k], values[k]), keys)

    def compare(kind, baseline, label):
        if baseline > 0:
            change = Fraction(total - baseline, baseline)
            percent = round(abs(change) * 100)
            if percent:
                direction = "افزایش" if change > 0 else "کاهش"
                add(kind, f"📊 وصول ثبت‌شده استان نسبت به {label} {percent}٪ {direction} داشت.")

    if before and totals[before[-1]]:
        compare("previous", sum(totals[before[-1]].values()), "روز کاری قبل")

    previous = Counter()
    for d in prior:
        previous.update(totals[d])
    month = previous.copy()
    month.update(current)
    old_leaders, new_leaders = leaders(previous), leaders(month)
    if old_leaders and len(new_leaders) == 1 and new_leaders != old_leaders:
        winner("new_leader", month, lambda n, a: f"👑 {n} با {money(a)} صدرنشین وصول ماه شد.")

    if len(prior) >= MIN_HISTORY:
        daily = [sum(totals[d].values()) for d in prior]
        if total > max(daily) > 0:
            add("record", "💎 امروز بالاترین مبلغ وصول روزانه استان در ماه جاری ثبت شد.")
        history = {k: [totals[d][k] for d in prior if k in totals[d]] for k in current}
        eligible = {k: seq for k, seq in history.items() if len(seq) >= MIN_HISTORY}
        records = {k: current[k] for k, seq in eligible.items() if current[k] > max(seq)}
        if records:
            # Single out the largest new personal record, not the greatest percentage.
            k = max(records, key=records.get)
            add("personal", f"🔥 {names[k]} با {money(current[k])} رکورد روزانه خود در این ماه را شکست.", [k])
        growth = {k: Fraction(current[k] * len(seq), sum(seq)) - 1
                  for k, seq in eligible.items() if sum(seq) > 0}
        winner("growth", {k: v for k, v in growth.items() if round(v * 100) > 0},
               lambda n, v: f"🚀 {n} با {round(v * 100)}٪ رشد نسبت به میانگین روزهای ثبت‌شده قبلی این ماه، بیشترین رشد را داشت.")
        old_rank, new_rank = ranks(previous), ranks(month)
        winner("climb", {k: old_rank[k] - new_rank[k] for k in current if k in old_rank},
               lambda n, a: f"📶 {n} با {a} پله، بیشترین صعود را در جدول ماهانه داشت.")
        compare("average", Fraction(sum(daily), len(daily)), "میانگین روزانه پیش از امروز در این ماه")
        above = sum(current[k] * len(seq) > sum(seq) for k, seq in eligible.items())
        if above:
            add("above", f"📈 {above} شعبه از {len(eligible)} شعبه دارای سابقه کافی، بالاتر از میانگین این ماه خود وصول داشتند.")

    boards = {d: top_five(totals[d]) for d in days}
    runs, returns, increases = {}, {}, {}
    for k in current:
        if k in boards[today]:
            streak = 1
            for d in reversed(before):
                if k not in boards[d]:
                    break
                streak += 1
            if streak >= 3:
                runs[k] = streak
            gap = 0
            for d in reversed(before):
                if not totals[d]:
                    break
                if k in boards[d]:
                    if gap >= 3:
                        returns[k] = gap
                    break
                gap += 1
        value, length = current[k], 1
        for d in reversed(before):
            if k not in totals[d] or totals[d][k] >= value:
                break
            value = totals[d][k]
            length += 1
        if length >= 3:
            increases[k] = length
    winner("return", returns, lambda n, v: f"🌱 {n} پس از {v} روز کاری به جمع پنج شعبه برتر بازگشت.")
    winner("run", runs, lambda n, v: f"⭐ {n} طی {v} روز کاری متوالی در جمع پنج شعبه برتر بود.")
    winner("rising", increases, lambda n, v: f"🎖 وصول {n} در {v} روز کاری پیاپی روند صعودی داشت.")
    if len(prior) >= MIN_HISTORY:
        appearances, first_places = Counter(), Counter()
        for d in prior + [today]:
            appearances.update(boards[d])
            first_places.update(leaders(totals[d]))
        winner("firsts", first_places, lambda n, v: f"🥇 {n} با {v} بار صدرنشینی، بیشترین رتبه نخست روزانه این ماه را دارد.")
        winner("appearances", appearances, lambda n, v: f"🏆 {n} با {v} بار حضور در جمع پنج شعبه برتر، پیشتاز این ماه است.")
    winner("staff", staff[today], lambda n, v: f"🤝 بیشترین وصول همکاران مربوط به {n} با {money(v)} بود.")
    if prior:
        winner("leader", month, lambda n, v: f"🏅 {n} با {money(v)} پیشتاز وصول ماه جاری است.")
        add("month", f"💰 مجموع وصول ثبت‌شده روزهای کاری این ماه: {money(sum(month.values()))}.")
    return candidates


def select_headlines(candidates, recent=()):
    # Suppress recurring subjects without storing a log or writing to the DB.
    repeated = {(kind, keys) for kind, keys, _ in recent}
    lines, used, families = [], set(), set()
    for kind, keys, text in sorted(candidates, key=lambda c: (c[0], c[1]) in repeated):
        family = "comparison" if kind in ("previous", "average") else kind
        if keys & used or family in families:
            continue
        used.update(keys)
        families.add(family)
        lines.append((kind, keys, text))
        if len(lines) == 5:
            break
    return lines


def format_report(day, date_label, days, rows, escape):
    names = {}
    totals = {d: {} for d in days}
    staff = {d: {} for d in days}
    deputy = 0
    for k, name, d, own, others, total in rows:
        names[k] = escape(" ".join(name.split()))
        if d not in totals:
            continue
        totals[d][k] = int(total or 0)
        staff[d][k] = int(others or 0)
        if d == day:
            deputy += int(own or 0)
    if not names or not days or day != days[-1]:
        return None

    current = totals[day]
    missing = [n for k, n in names.items() if k not in current]
    total = sum(current.values())
    divider = "━━━━━━━━━━━━━━━━━━"
    lines = ["📊 *گزارش پایان روز وصول مطالبات*", f"📅 {date_label} | 🕗 ساعت ۲۰:۰۰", divider,
             f"💰 *کل وصول استان: {money(total)}*",
             f"👤 سهم معاونین: {money(deputy)}",
             f"👥 سهم همکاران: {money(sum(staff[day].values()))}", ""]
    best = top_five(current)
    if best:
        title = "۵ شعبه برتر امروز" if len(best) == 5 else "شعب برتر امروز"
        lines.append(f"🏆 *{title}*")
        ranking = ranks(current)
        medals = {1: "🥇", 2: "🥈", 3: "🥉"}
        for k in best:
            rank = ranking[k]
            lines.append(f"{medals.get(rank, str(rank) + '.')} {names[k]}: {money(current[k])}")
        lines.append("")
    lines.extend([divider, "📈 *خلاصه عملکرد*", ""])
    if not current:
        lines.append("تا این ساعت هیچ شعبه‌ای گزارش امروز را ثبت نکرده است.")
    elif not total:
        lines.append("مبلغ وصولی تمام شعب ثبت‌کننده امروز صفر بوده است.")
    else:
        recent = select_headlines(insights(names, days[:-1], totals, staff)) if len(days) > 1 else []
        selected = select_headlines(insights(names, days, totals, staff), recent)
        if not selected:
            lines.append(f"📊 میانگین وصول هر شعبه ثبت‌کننده: {money(rounded(total, len(current)))}")
        lines.extend(text for _, _, text in selected)
    rate = rounded(100 * len(current), len(names))
    lines.extend(["", divider, "📋 *وضعیت ثبت روزانه*",
                  f"✅ {len(current)} از {len(names)} شعبه | مشارکت {rate}٪", ""])
    if missing:
        lines.append("🔴 *شعب فاقد ثبت وصولی امروز:*")
        lines.extend(f"▫️ {name}" for name in missing)
        lines.extend(["", "🔔 *یادآوری:* معاونین محترم شعب، لطفاً ثبت روزانه وصولی شعبه را در برنامه کاری خود قرار دهید."])
    else:
        lines.append("🌟 تمامی شعب استان عملکرد امروز را ثبت کردند. از نظم و همراهی معاونین محترم سپاسگزاریم.")
    lines.extend(["", divider, "🌹 سپاس از تلاش و همراهی ارزشمند همکاران گرامی"])
    return "\n".join(lines).translate(FA)
