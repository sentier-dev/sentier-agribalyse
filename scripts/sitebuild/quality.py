"""Build views of the formal checks of the identified inventory."""

from pathlib import Path
import subprocess
import tempfile

from .text import esc

CHECKS = {
    "reference": ("Reference product", "One reference output agrees with the declared product, unit and amount."),
    "suppliers": ("Supplier links", "Each technosphere exchange resolves to a unique supplier number in the same unit."),
    "exchanges": ("Inventory content", "The dataset has at least one exchange besides its reference output."),
    "uncertainty": ("Uncertainty coverage", "Each non-production exchange declares a distribution with a nonzero spread."),
    "signs": ("Exchange signs", "Negative amounts are flagged for review. Some represent credits or avoided burdens."),
}


def measure(site, archive, download):
    record = site.last_run or {}
    files = (record.get("summary") or {}).get("files") or []
    target = next((f for f in files if f["name"].endswith("-ecospold1.zip")), None)
    if not target or not (archive or download):
        return None
    when = (record.get("run") or {}).get("started") or (record.get("local") or {}).get("started")
    if not when:
        return None
    digest = target["sha256"]
    from release_build.inventory_quality import assess

    def run(path):
        return assess(path, site.root / "quality/criteria.json", expected_digest=digest,
                      year=int(when[:4]), case_codes={str(code) for code in site.datasets})

    if archive:
        return run(archive)
    for release in record.get("releases") or []:
        if any(a["name"] == target["name"] and a.get("sha256") == digest for a in release["assets"]):
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "inventory.zip"
                subprocess.run(["gh", "release", "download", release["tag"], "--repo", site.built_by,
                                "--pattern", target["name"], "--output", str(path)], check=True)
                return run(path)
    return None


def not_ours(site):
    """One sentence that keeps these checks apart from the provider's own validation."""
    return (f'These are checks of this workspace. They are not {esc(site.provider)}\'s assessment of its data, '
            f'and they say nothing about {esc(site.provider)}\'s own validation.')


def not_passed(q):
    """The checks that at least one dataset does not pass, as "label: count", in the order of CHECKS."""
    return [f'{label.lower()} {q["criteria"][key].get("fail", 0):,}'
            for key, (label, _) in CHECKS.items() if q["criteria"][key].get("fail", 0)]


def overview(site):
    q = site.quality
    if not q:
        return '<p>No formal checks were run on the inventories of this build. <a href="quality.html">The checks</a></p>'
    failed = not_passed(q)
    counts = ('Datasets that do not pass a check: ' + ', '.join(failed) + '. ') if failed else 'Every dataset passes every check. '
    return (f'<p>Five formal checks were run on the {q["graded"]:,} datasets of this build. {counts}'
            f'{not_ours(site)} <a href="quality.html">See the checks and what each one counts</a>.</p>')


def detail(site):
    q = site.quality
    intro = ('<p>This workspace runs five formal checks on each inventory in the patched ecoSpold build. '
             'The checks describe the structure and documentation of an inventory: whether a field is filled in '
             'and whether a link resolves. They do not judge whether an exchange amount represents real production; '
             f'that needs a field measurement or an independent study. {not_ours(site)}</p>')
    if not q:
        return intro + '<p>No matching inventory archive was checked for this build.</p>'
    check_rows = ""
    for key, (label, why) in CHECKS.items():
        counts = q["criteria"][key]
        check_rows += (f'<tr><th scope="row">{label}</th><td>{why}</td>'
                       + "".join(f'<td>{counts.get(s, 0):,}</td>' for s in ("pass", "warn", "fail", "absent", "not_applicable"))
                       + '</tr>')
    record = site.last_run or {}
    tag = (record.get("summary") or {}).get("tag") or "Untagged build"
    identity = (f'<p><a href="{esc(site.walk_page)}">{esc(tag)}</a> · '
                f'ecoSpold archive <code>{esc(q["archive_sha256"][:12])}</code></p>')
    return (intro + identity
            + f'<div class="tally"><div><strong>{q["graded"]:,} of {q["datasets"]:,}</strong> Datasets checked</div></div>'
            '<h2>What the checks counted</h2><div class="table-wrap"><table><thead><tr><th>Check</th><th>What it counts</th>'
            '<th>Passed</th><th>Warning</th><th>Not passed</th><th>Missing evidence</th><th>Inapplicable</th></tr></thead>'
            f'<tbody>{check_rows}</tbody></table></div>'
            '<p>A dataset is counted once in each row. A check that a dataset does not pass says that the files do not '
            'hold what the check looks for, such as a declared uncertainty. It does not say that the dataset is wrong.</p>'
            '<h2>Data period and geography</h2>'
            f'<p>Of {q["datasets"]:,} inventories, {q["periods"].get("dated",0):,} declare the end year of their data period. '
            f'For {q["periods"].get("past_end_year",0):,}, that year precedes the build year ({q["year"]}). '
            f'The stated geography matches the supplier in {q["supplier_geography"].get("match", 0):,} of '
            f'{q["supplier_geography"].get("comparable", 0):,} inputs with both locations recorded. '
            'A date and a location alone cannot establish technological and geographical fit for an intended use, '
            'and these checks hold nothing on which precision could be rated. They are therefore not an '
            'Environmental Footprint data quality rating.</p>'
            '<p><a href="cases.html">Inspect evidence by case</a> · <a href="api/v1/inventory-quality.json">Download the measurements</a></p>')


def case_summary(site, f):
    q = site.quality or {}
    results = q.get("case_datasets", {})
    body = []
    for dataset in f["datasets"]:
        result = results.get(str(dataset["code"]))
        if not result or dataset.get("role", "subject") != "subject":
            continue
        said = []
        for state, words in (("fail", "not passed"), ("warn", "warning")):
            names = [name.lower() for key, (name, _) in CHECKS.items() if result["criteria"][key] == state]
            if names:
                said.append(f'{words}: {esc(", ".join(names))}')
        body.append(f'<li>{esc(dataset["name"])} ({esc(dataset["location"])}) · '
                    + ("; ".join(said) if said else "passes the five checks") + '</li>')
    return ('<h2>Formal checks in the patched build</h2><ul>' + "".join(body) +
            f'</ul><p>{not_ours(site)} <a href="../quality.html">What the checks count</a></p>') if body else ""
