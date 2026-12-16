"""Draw the four GBP sheets from the architectural RVT with rvt-sheets."""
import html
import json
import os
import re
from pathlib import Path


def render(raw, output, cache=None):
    import cairosvg
    from rvtsheets.drawings import Model
    from rvtsheets.reader import File, path

    source = raw / 'HKUST-SHAW-BKC-AR.rvt'
    if cache:
        # Reuse only vector sheets from a matching RVT, never existing PDFs.
        import hashlib
        with source.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha1').hexdigest()
        folder, = [p.parent for p in (cache / 'cache').glob('*/meta.json')
                   if json.loads(p.read_text())['parts']['file'] == digest]
        inventory = json.loads((cache / 'inventory.json').read_text())
        doc = {'sheets': {s['id']: s for s in inventory['sheets']},
               'views': {v['id']: v for v in inventory['plans']}}
        print('Using matching SVG cache', folder)
    else:
        reader = Path(os.environ['RVT_READER_DIR'])
        print('Reading', source, flush=True)
        model = File(str(source))
        # Recover names used by the reader from this document.
        for kind, classes, field in [
            ('category', ['CategoryElem'], 'm_pCategory'),
            ('param', ['ParamElemProject', 'ParamElemExternal', 'ParamElemFamily'], 'm_pParamElem'),
        ]:
            names = {r['id']: path(r['fields'], field, 'm_name') or r['fields'].get('m_name')
                     for r in model.recs(*classes)}
            (reader / (kind + '_names.json')).write_text(json.dumps({k:v for k,v in names.items() if v}))
        del model
        drawing = Model(str(source))
        _, doc = drawing.decoder()
    grids = json.loads(Path(__file__).with_name('shaw_grids.json').read_text())
    pattern = re.compile(r'(<text\b[^>]*\bdata-e="(\d+)"[^>]*><tspan\b[^>]*>)(0|View Name|View Scale)(</tspan></text>)')
    for number, floor in enumerate(['LGF', 'GF', '1F', '2F'], 1):
        code = f'1917/GBP/{number:03d}'
        sheet, = [s for s in doc['sheets'].values() if s.get('sheetNumber') == code]
        viewport = next(v for v in sheet['viewports'] if doc['views'].get(v['view'], {}).get('kind') == 'plan')
        view = doc['views'][viewport['view']]
        print('Rendering', code, view['name'], flush=True)
        svg = ((folder / f"sheet_{sheet['id']}.svg").read_text()
               if cache else drawing.svg('sheet', sheet['id']))

        def restore(match):
            start, element, label, end = match.groups()
            value = grids.get(element) if label == '0' else None
            if element == str(viewport['id']):
                value = {'View Name': view.get('description') or view['name'],
                         'View Scale': f"1:{view['scale']}"}.get(label)
            return start + html.escape(value) + end if value else match.group()

        filename = f'{source.stem}__GBP-{number:03d}__{floor}.pdf'
        cairosvg.svg2pdf(bytestring=pattern.sub(restore, svg).encode(), write_to=str(output / filename))
