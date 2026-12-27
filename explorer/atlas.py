"""Generate a read-only portable example from synthetic seed data only."""
import json
from pathlib import Path
from .service import UI, seed, core


def export(path):
    with core.connect(":memory:") as db:
        seed(db)
        catalog = core.products(db)
        items = {}
        for product in catalog:
            name = product["name"]
            core.save(db, name, "Daily volume", "day", "records", "")
            data = db.execute(f"""select category,strftime(ts,'%Y-%m-%d'),count(*),sum(amount)
                            from {core.table(product['active'])} group by 1,2 order by 1,2""").fetchall()
            items[name] = dict(data=data, runs=core.history(db, name), views=core.views(db, name))
        snapshot = json.dumps(dict(catalog=catalog, products=items)).replace("<", "\\u003c")
    html = (UI/"index.html").read_text()
    html = html.replace('<link rel="stylesheet" href="/ui.css">', '<style>'+(UI/"ui.css").read_text()+'</style>')
    html = html.replace('<script src="/ui.js"></script>',
                        '<script>window.MDE='+snapshot+';</script><script>'+(UI/"ui.js").read_text()+'</script>')
    html = html.replace('LOCAL WORKSPACE', 'OFFLINE DEMO').replace('<article>', '<article><p>Read-only demo · Synthetic data · June 2026</p>')
    path.write_text(html, encoding="utf-8")


if __name__ == "__main__":
    Path(".local").mkdir(exist_ok=True)
    export(Path(".local/myDataExplored.html"))
