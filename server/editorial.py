"""Project-scoped decisions and a concise, deterministic report for editors."""

from collections import Counter
from hashlib import blake2s


def disposition(p, flags):
    active, hidden = [], []
    accepted, ignored = set(p.accepted), set(p.ignored)
    for f in flags:
        # Match the same voices and musical evidence, even if a different
        # finding was inserted earlier or the bar's playback position shifted.
        evidence = f"{f['voices']}|{f['detail']}"
        digest = blake2s(evidence.encode(), digest_size=12).hexdigest()
        f["id"] = f"{f['rule']}:{f['bar'] + 1}:{f['tick']}:{digest}"
        f["severity"] = {1: "low", 2: "medium", 3: "high"}[f["weight"]]
        (hidden if f["id"] in accepted or f["rule"] in ignored else active).append(f)
    return active, hidden


def report(p, flags, hidden, rules, score):
    levels = Counter(f["severity"] for f in flags)
    count = len({f["bar"] for f in flags})
    rating = "Insufficient evidence" if score is None else f"{score}/100"
    ignored = len(set(p.ignored))
    lines = [
        p.title,
        f"{len(p.bars)} bars · {p.key} · {p.meter} · A4 = {p.tuning:g} Hz",
        f"{p.continuo_style.capitalize()} continuo · {p.ornament_style} ornaments",
        "",
        f"Editorial score {rating}",
        f"{len(flags)} open findings in {count} bars · {levels['high']} high · {levels['medium']} medium · {levels['low']} low",
        f"Excluded findings · {len(hidden)}    Ignored rules · {ignored}",
        "",
    ]
    if flags:
        lines.append("Review priorities")
        ordered = sorted(flags, key=lambda f: (-f["weight"], f["bar"], f["tick"]))
        for f in ordered[:8]:
            rule = rules[f["rule"]][1]
            beat = 1 + f["tick"] / (16 / int(p.meter[-1]))
            lines += [
                f"Bar {f['bar'] + 1}, beat {beat:g} · {f['severity']} · {f['title']}",
                f["detail"],
                f["advice"],
                f"{rule['author']} · {rule['locator']}",
                rule["url"],
                "",
            ]
        if len(ordered) > 8:
            lines.append(f"{len(ordered) - 8} further findings in the studio.")
    else:
        lines.append("No open findings under the current checks.")
    lines.append(
        "The editorial score reflects these checks and choices. Verify the transcription against the recording."
    )
    return "\n".join(lines)
