"""Standalone visual report using only the existing triage result model."""
import html
from collections.abc import Callable, Mapping, Sequence

from .compare import Change

_STYLE = """
:root{color-scheme:light dark;font:16px/1.55 system-ui,sans-serif;
  color:#17191f;background:#f6f7fa;--paper:#fff;--line:#c9ccd5;--muted:#505767;
  --fault:#9f1e27;--good:#17633e}
@media(prefers-color-scheme:dark){:root{color:#eef0f6;background:#15171d;
  --paper:#1d2028;--line:#505666;--muted:#b7bfce;--fault:#ffa1aa;--good:#8ee0b3}}
*{box-sizing:border-box}body{margin:0}
main{max-width:62rem;margin:auto;padding:clamp(1rem,4vw,3rem)}
h1{font-size:clamp(2rem,6vw,3.5rem);line-height:1.1;letter-spacing:-.04em;margin:.35rem 0}
p{margin:.65rem 0;color:var(--muted)}.label{font:600 .8rem/1.4 system-ui;letter-spacing:.12em;text-transform:uppercase}
.gate{font-weight:700;border:1px solid var(--line);background:var(--paper);border-radius:.8rem;padding:.8rem 1rem}
.gate-failed{color:var(--fault)}.gate-passed{color:var(--good)}
dl{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(8rem,100%),1fr));gap:.6rem;margin:1.1rem 0}
dl div,details{background:var(--paper);border:1px solid var(--line);border-radius:.7rem}
dl div{padding:.65rem .8rem}dt{font-size:.85rem;color:var(--muted)}dd{font-size:1.65rem;font-weight:650;margin:0}
details{margin:.55rem 0}summary{padding:.9rem 1rem;font-weight:650;cursor:pointer}
summary:focus-visible{outline:2px solid currentColor;outline-offset:3px}
ul{margin:0;padding:0 1rem .85rem 2rem}li+li{margin-top:.6rem}
li{overflow-wrap:anywhere}.state{color:var(--muted);display:block;font-size:.85rem}
footer{margin-top:1.6rem;font-size:.85rem;color:var(--muted)}
"""


def render_offline(
    changes: Sequence[Change],
    counts: Mapping[str, int],
    titles: Mapping[str, str],
    *,
    gate: str,
    blocking_results: str,
    summary_only: bool,
    visible: Callable[[str], str],
) -> str:
    """Render counts and labels without raw paths, failure messages, or traces."""
    labels = dict(titles, mixed_head="Mixed current outcomes")
    cards = "".join(
        f"<div><dt>{label}</dt><dd>{counts[key]}</dd></div>"
        for key, label in labels.items()
    )
    status = {
        "failed": "Failed: the selected CI gate found a regression or blocking result.",
        "passed": "Passed: the selected CI gate found no blocking result.",
        "disabled": "Disabled: this report did not enforce a CI gate.",
    }[gate]
    blocked = f"<p>Blocking results: {html.escape(blocking_results)}</p>" if blocking_results else ""
    sections: list[str] = []
    if not summary_only:
        groups: dict[str, list[str]] = {key: [] for key in labels}
        for row in changes:
            title = html.escape(visible(row.key.label))
            old = row.base.worst.label if row.base else "absent"
            new = row.head.worst.label if row.head else "absent"
            item = f"<li>{title}<span class=\"state\">Baseline: {old} · Current: {new}</span></li>"
            if row.category in groups:
                groups[row.category].append(item)
            if row.head and row.head.mixed:
                groups["mixed_head"].append(item)
        for key, title in labels.items():
            if not groups[key]:
                continue
            open_attr = " open" if key == "new_failure" else ""
            hint = (
                "<p>Pass and failure were both observed; this alone does not prove flakiness.</p>"
                if key == "mixed_head" else ""
            )
            sections.append(
                f"<details{open_attr}><summary>{title} ({counts[key]})</summary>"
                f"<ul>{''.join(groups[key])}</ul>{hint}</details>"
            )
    body = "".join(sections) or (
        "<p>Counts only. Individual cases were omitted.</p>" if summary_only else
        "<p>No changes were found in the categories above.</p>"
    )
    return (
        "<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
        "style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'\">"
        f"<title>JUnit Triage report</title><style>{_STYLE}</style></head><body><main>"
        '<p class="label">Baseline vs. current</p><h1>JUnit Triage</h1>'
        "<p>See what changed between two test runs.</p>"
        f'<p class="gate gate-{gate}"><strong>CI gate:</strong> {status}</p>{blocked}'
        f'<dl aria-label="Comparison counts">{cards}</dl>{body}'
        "<footer>Standalone report. No scripts, uploads, or external assets. "
        "Test names can contain internal details; review before sharing.</footer>"
        "</main></body></html>\n"
    )
