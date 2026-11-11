#!/usr/bin/env python3
"""Automatically split engineering drawing sheets into separate drawing panels.

No module counts, grids, crop coordinates, model downloads, or API keys needed.
Coordinates in the manifest are PDF points, measured from the top-left.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import io
import json
import math
from pathlib import Path
import sys

import numpy as np
import pypdfium2 as pdfium
from PIL import Image, ImageDraw, ImageFont
from pypdf import PageObject, PdfReader, PdfWriter, Transformation
from pypdf.generic import RectangleObject


def runs(values):
    """Contiguous True intervals, as half-open index pairs."""
    indices = np.flatnonzero(values)
    if not len(indices):
        return []
    return [(int(part[0]), int(part[-1]) + 1)
            for part in np.split(indices, np.flatnonzero(np.diff(indices) > 1) + 1)]


def canonical_page(page):
    """Make rotated pages and existing CropBoxes use a zero-origin visible page."""
    page = copy.copy(page)
    if page.rotation:
        page.transfer_rotation_to_content()
    box = page.cropbox
    media = page.mediabox
    if (abs(float(box.left)) < 1e-6 and abs(float(box.bottom)) < 1e-6
            and abs(float(media.left)) < 1e-6 and abs(float(media.bottom)) < 1e-6
            and abs(float(box.width-media.width)) < 1e-6
            and abs(float(box.height-media.height)) < 1e-6):
        page.pop('/Annots', None)
        return page
    result = PageObject.create_blank_page(width=float(box.width), height=float(box.height))
    result.merge_transformed_page(page, Transformation().translate(-float(box.left), -float(box.bottom)))
    result.pop('/Annots', None)
    return result


def page_bytes(page):
    writer = PdfWriter()
    writer.add_page(page)
    stream = io.BytesIO()
    writer.write(stream)
    return stream.getvalue()


def ink_bounds(mask, box):
    x0, y0, x1, y1 = box
    sub = mask[y0:y1, x0:x1]
    yy = np.flatnonzero(sub.any(axis=1))
    xx = np.flatnonzero(sub.any(axis=0))
    if not len(xx) or not len(yy):
        return None
    return (x0 + int(xx[0]), y0 + int(yy[0]),
            x0 + int(xx[-1]) + 1, y0 + int(yy[-1]) + 1)


def sheet_area(mask):
    """Find long frame rules and an edge title block with table separators.

    Use rule coverage rather than a fixed fraction to support different sheets,
    including scanned PDFs. No column is removed if a long rule is absent.
    """
    h, w = mask.shape
    v = runs(mask.sum(axis=0) > h * .68)
    horizontal = runs(mask.sum(axis=1) > w * .65)
    # Prefer inner rules on double-framed sheets; omit raster edge artifacts.
    lefts = [b for a, b in v if .002 * w < a < .08 * w]
    rights = [a for a, b in v if .92 * w < a < .995 * w]
    tops = [b for a, b in horizontal if .002 * h < a < .08 * h]
    bottoms = [a for a, b in horizontal if .92 * h < a < .995 * h]
    x0 = max(lefts, default=0)
    x1 = min(rights, default=w)
    y0 = max(tops, default=0)
    y1 = min(bottoms, default=h)
    # Require a full-length boundary AND several table separators on its outer
    # side. This distinguishes title blocks from a long wall or dimension line.
    vertical = runs(mask[y0:y1].sum(axis=0) > .82*(y1-y0))
    horizontal = runs(mask[:,x0:x1].sum(axis=1) > .82*(x1-x0))
    candidates = []
    for side, rule_set in [('right', vertical), ('left', vertical),
                            ('bottom', horizontal), ('top', horizontal)]:
        for a,b in rule_set:
            if side == 'right' and .65*w < a < .94*w and x1-a > .035*w:
                strip = mask[y0+2:y1-2,b+2:x1-2]
                region = (a,y0,x1,y1)
                outer = strip.sum(axis=1) > .65*strip.shape[1]
                thickness = (x1-a)/w
            elif side == 'left' and .06*w < b < .35*w and b-x0 > .035*w:
                strip = mask[y0+2:y1-2,x0+2:a-2]
                region = (x0,y0,b,y1)
                outer = strip.sum(axis=1) > .65*strip.shape[1]
                thickness = (b-x0)/w
            elif side == 'bottom' and .65*h < a < .94*h and y1-a > .035*h:
                strip = mask[b+2:y1-2,x0+2:x1-2]
                region = (x0,a,x1,y1)
                outer = strip.sum(axis=0) > .65*strip.shape[0]
                thickness = (y1-a)/h
            elif side == 'top' and .06*h < b < .35*h and b-y0 > .035*h:
                strip = mask[y0+2:a-2,x0+2:x1-2]
                region = (x0,y0,x1,b)
                outer = strip.sum(axis=0) > .65*strip.shape[0]
                thickness = (b-y0)/h
            else:
                continue
            separators = len(runs(outer))
            if separators >= 4:
                candidates.append((separators+thickness*10, side, region))
    warnings = []
    title = None
    if candidates:
        _, side, region = max(candidates, key=lambda c:c[0])
        title = {'side': side, 'bbox_px': region}
        if side == 'right': x1 = region[0]
        elif side == 'left': x0 = region[2]
        elif side == 'bottom': y1 = region[1]
        elif side == 'top': y0 = region[3]
    else:
        warnings.append('No framed title block detected; outer content retained.')
    # Remove line thickness and a narrow halo, but never a fixed title-block strip.
    inset = max(2, round(min(w, h)*.002))
    area = (x0+inset, y0+inset, x1-inset, y1-inset)
    return area, title, warnings


def geometry_mask(textpage, height, mask, sx, sy):
    """Remove actual PDF text for assessing drawing support, not crop boundaries."""
    geom = mask.copy()
    for i in range(textpage.count_chars()):
        left, bottom, right, top = textpage.get_charbox(i)
        x0 = max(0, math.floor(left*sx)-1)
        y0 = max(0, math.floor((height-top)*sy)-1)
        x1 = min(mask.shape[1], math.ceil(right*sx)+1)
        y1 = min(mask.shape[0], math.ceil((height-bottom)*sy)+1)
        geom[y0:y1, x0:x1] = False
    # Outlined CAD lettering and scans have no extractable characters. Require
    # long straight strokes as well, so their captions cannot become panels.
    horizontal = np.zeros_like(geom)
    vertical = np.zeros_like(geom)
    for source, target, minimum in [(geom, horizontal, max(12, round(mask.shape[1]*.022))),
                                     (geom.T, vertical.T, max(12, round(mask.shape[0]*.022)))]:
        padded = np.pad(source, ((0, 0), (1, 1)))
        change = np.diff(padded.astype(np.int8), axis=1)
        sr, sc = np.where(change == 1)
        er, ec = np.where(change == -1)
        for row, start, end in zip(sr, sc, ec):
            if end-start >= minimum:
                target[row, start:end] = True
    # Binary, separable dilation avoids a costly general-purpose rank filter
    # on large architectural sheets. This is a 5x5 maximum over a boolean mask.
    spread_y = vertical.copy()
    for offset in (1,2):
        spread_y[offset:] |= vertical[:-offset]
        spread_y[:-offset] |= vertical[offset:]
    expanded = spread_y.copy()
    for offset in (1,2):
        expanded[:,offset:] |= spread_y[:,:-offset]
        expanded[:,:-offset] |= spread_y[:,offset:]
    return horizontal | vertical, horizontal & expanded


def supported(mask, geom, box, page_shape):
    """Reject little isolated dimensions, captions, stamps and note fragments."""
    tight = ink_bounds(mask, box)
    if tight is None:
        return False
    x0, y0, x1, y1 = tight
    ph, pw = page_shape
    bw, bh = x1-x0, y1-y0
    if bw < .065*pw or bh < .07*ph or bw*bh < .009*pw*ph:
        return False
    strokes, junctions = geom
    g = strokes[y0:y1, x0:x1]
    # A panel must contain more geometry than a small title or dimension strip.
    if int(g.sum()) < max(100, .00015*pw*ph):
        return False
    row_support = int((g.sum(axis=1) >= 2).sum())
    col_support = int((g.sum(axis=0) >= 2).sum())
    cross = junctions[y0:y1,x0:x1]
    # Several horizontal/vertical junctions distinguish real structure from a
    # long isolated frame rule plus a distant underlined note.
    junction_cols = len(runs(cross.any(axis=0)))
    junction_rows = len(runs(cross.any(axis=1)))
    has_corners = ((junction_cols >= 2 and junction_rows >= 2)
                   or (junction_cols >= 3 and junction_rows >= 1)
                   or (junction_cols >= 1 and junction_rows >= 3))
    return row_support >= .035*ph and col_support >= .025*pw and has_corners


def split_regions(mask, geom, area, gap_fraction=.006):
    """Recursive XY-cut using wide, nearly empty gutters and drawing support.

    Each branch chooses its own axis and split points. This allows different
    row heights, different counts per row, and a single unsplit drawing.
    """
    ph, pw = mask.shape
    leaves = []
    auxiliary = []

    def visit(box, depth=0):
        tight = ink_bounds(mask, box)
        if tight is None:
            return
        if depth >= 16:
            leaves.append(tight)
            return
        x0, y0, x1, y1 = tight
        sub = mask[y0:y1, x0:x1]
        options = []
        for axis, profile, dimension in [('x', sub.sum(axis=0), pw), ('y', sub.sum(axis=1), ph)]:
            # Permit at most 1-2 isolated dark pixels, never a real drawing rule.
            empty = profile <= max(1, int(min(sub.shape)*.0015))
            for lo, hi in runs(empty):
                gap = hi-lo
                if gap < max(6, dimension*gap_fraction):
                    continue
                cut = (lo+hi)//2
                if axis == 'x':
                    a, b = (x0, y0, x0+cut, y1), (x0+cut, y0, x1, y1)
                else:
                    a, b = (x0, y0, x1, y0+cut), (x0, y0+cut, x1, y1)
                good_a = supported(mask, geom, a, mask.shape)
                good_b = supported(mask, geom, b, mask.shape)
                if not good_a and not good_b:
                    continue
                if not (good_a and good_b):
                    # Only trim isolated annotations across a very broad gap.
                    # Nearby captions stay with their drawing.
                    if axis != 'x' or gap/dimension < .04:
                        continue
                    keep, discard = (a,b) if good_a else (b,a)
                    # Only treat a detached right-side note column as auxiliary.
                    # Never drop a caption below/above a view or an isolated
                    # small view on the left merely because it has sparse lines.
                    if discard[0] < .58*pw:
                        continue
                    options.append((gap/dimension, keep, None, discard))
                    continue
                ink_a = int(mask[a[1]:a[3], a[0]:a[2]].sum())
                ink_b = int(mask[b[1]:b[3], b[0]:b[2]].sum())
                if min(ink_a, ink_b) < .035*(ink_a+ink_b):
                    continue
                options.append((gap/dimension, a, b, None))
        if not options:
            leaves.append(tight)
        else:
            _, a, b, discard = max(options, key=lambda v: v[0])
            visit(a, depth+1)
            if b is not None:
                visit(b, depth+1)
            if discard is not None:
                auxiliary.append(ink_bounds(mask, discard))

    visit(area)
    # Cluster similar top edges into rows, then order panels left to right.
    ordered = []
    pending = sorted(leaves, key=lambda b: (b[1], b[0]))
    while pending:
        top = pending[0][1]
        row = [b for b in pending if b[1] <= top+.065*ph]
        pending = [b for b in pending if b not in row]
        ordered.extend(sorted(row, key=lambda b: b[0]))
    return ordered, [b for b in auxiliary if b is not None]


def crop_pdf(page, box, path, raster=None, dpi=120):
    x0, top, x1, bottom = box
    if raster is not None:
        raster.convert('RGB').save(path, 'PDF', resolution=dpi)
        return
    source = copy.copy(page)
    height = float(page.mediabox.height)
    source.cropbox = RectangleObject([x0, height-bottom, x1, height-top])
    result = PageObject.create_blank_page(width=x1-x0, height=bottom-top)
    result.merge_transformed_page(source, Transformation().translate(-x0, -(height-bottom)))
    result.pop('/Annots', None)
    writer = PdfWriter()
    writer.add_page(result)
    writer.add_metadata({'/Producer': 'Automatic MiC drawing-panel splitter'})
    with path.open('wb') as f:
        writer.write(f)


def preview(image, area, boxes, path):
    image = image.convert('RGB').copy()
    draw = ImageDraw.Draw(image)
    colors = ['#d92828', '#006ac6', '#10813f', '#a22cc0', '#d67800', '#008e92']
    try:
        font = ImageFont.truetype('DejaVuSans.ttf', max(20, image.width//65))
    except OSError:
        font = ImageFont.load_default(size=max(20, image.width//65))
    draw.rectangle(area, outline='#777777', width=2)
    for i, b in enumerate(boxes, 1):
        color = colors[(i-1) % len(colors)]
        draw.rectangle(b, outline=color, width=max(2, image.width//700))
        x, y = b[:2]
        label = str(i)
        bounds = draw.textbbox((x+5, y+3), label, font=font)
        draw.rectangle((x, y, bounds[2]+5, bounds[3]+5), fill=color)
        draw.text((x+5, y+3), label, fill='white', font=font)
    image.thumbnail((1600, 1600))
    image.save(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', nargs='?', type=Path, default=Path('datasets/mic/raw_pdfs'))
    parser.add_argument('output', nargs='?', type=Path, default=Path('datasets/mic/panels'))
    parser.add_argument('--pattern', default='*.pdf', help='Filename glob, default *.pdf; recursive search')
    parser.add_argument('--dpi', type=int, default=120, help='Detection/rendering resolution (default 120)')
    parser.add_argument('--gap', type=float, default=.006,
                        help='Minimum whitespace gap as fraction of sheet dimension (default .006)')
    parser.add_argument('--padding', type=float, default=4.0, help='Margin around each panel in PDF points')
    parser.add_argument('--rasterize', action='store_true',
                        help='Image-only PDFs; removes hidden text/content outside each crop')
    parser.add_argument('--audit-only', action='store_true', help='Write previews/manifest without output PDFs')
    parser.add_argument('--overwrite', action='store_true', help='Replace this source file\'s existing output folder')
    args = parser.parse_args()
    if args.dpi < 72 or args.dpi > 400:
        parser.error('--dpi must be between 72 and 400')
    if not .003 <= args.gap <= .08:
        parser.error('--gap must be between .003 and .08')
    if args.padding < 0:
        parser.error('--padding must be nonnegative')
    source_dir = args.input.resolve()
    output_dir = args.output.resolve()
    if not source_dir.is_dir():
        parser.error(f'Input folder not found: {source_dir}')
    if output_dir == source_dir or source_dir in output_dir.parents:
        parser.error('Output must be outside the input folder, to avoid reprocessing outputs.')
    files = sorted(p for p in source_dir.rglob(args.pattern) if p.is_file() and p.suffix.lower() == '.pdf')
    if not files:
        parser.error('No matching PDFs in the input folder.')
    output_dir.mkdir(parents=True, exist_ok=True)
    report = {'method': 'frame/title-block detection + recursive whitespace XY-cut',
              'unit': 'drawing panel; connected physical units in one view remain together',
              'coordinates': 'PDF points from top-left of normalized visible source page',
              'input': str(source_dir), 'settings': {'dpi': args.dpi, 'gap': args.gap,
              'padding': args.padding, 'rasterize': args.rasterize}, 'files': [], 'errors': []}
    total_pages = total_panels = 0
    for f in files:
        relative = f.relative_to(source_dir)
        destination = output_dir / relative.parent / f.stem
        # Refuse accidental overwrites; the source is never modified.
        if destination.exists() and not args.overwrite:
            report['errors'].append({'file': str(relative), 'error': 'Output exists; use --overwrite or a new output folder.'})
            continue
        if destination.exists():
            import shutil
            shutil.rmtree(destination)
        destination.mkdir(parents=True)
        file_record = {'source': str(relative), 'sha256': hashlib.sha256(f.read_bytes()).hexdigest(), 'pages': []}
        report['files'].append(file_record)
        try:
            reader = PdfReader(f)
            for pnum, original in enumerate(reader.pages, 1):
                page_record = {'page': pnum, 'panels': [], 'warnings': [], 'status': 'automatic_unreviewed'}
                file_record['pages'].append(page_record)
                try:
                    page = canonical_page(original)
                    with pdfium.PdfDocument(page_bytes(page)) as pl:
                        pp = pl[0]
                        width, height = pp.get_size()
                        textpage = pp.get_textpage()
                        bitmap = pp.render(scale=args.dpi/72)
                        image = bitmap.to_pil().convert('RGB')
                        bitmap.close()
                        mask = np.asarray(image.convert('L')) < 210
                        sx, sy = image.width/width, image.height/height
                        area, title, warnings = sheet_area(mask)
                        geom = geometry_mask(textpage, height, mask, sx, sy)
                        boxes, auxiliary = split_regions(mask, geom, area, args.gap)
                        page_record['auxiliary_regions_pt'] = [[round(b[0]/sx,3),round(b[1]/sy,3),
                            round(b[2]/sx,3),round(b[3]/sy,3)] for b in auxiliary]
                        page_record['warnings'].extend(warnings)
                        page_record['source_size_pt'] = [width, height]
                        page_record['drawing_area_pt'] = [area[0]/sx, area[1]/sy, area[2]/sx, area[3]/sy]
                        page_record['titleblock'] = None if title is None else {
                            'side': title['side'], 'bbox_pt': [round(v/(sx if i%2==0 else sy),3)
                                for i,v in enumerate(title['bbox_px'])]}
                        if not boxes:
                            page_record['warnings'].append('No foreground drawing detected.')
                        if len(boxes) == 1:
                            page_record['warnings'].append('One panel found; crowded/connected views may remain together.')
                        padded = []
                        # Clip padding at the midpoint to neighboring boxes so no adjacent
                        # panel leaks into the crop even with a user-specified large margin.
                        for b in boxes:
                            px, py = math.ceil(args.padding*sx), math.ceil(args.padding*sy)
                            x0, y0, x1, y1 = b
                            limits = list(area)
                            for other in boxes:
                                if other == b:
                                    continue
                                a0, b0, a1, b1 = other
                                if min(y1,b1) > max(y0,b0):
                                    if a1 <= x0: limits[0] = max(limits[0], math.ceil((a1+x0)/2))
                                    if a0 >= x1: limits[2] = min(limits[2], math.floor((a0+x1)/2))
                                if min(x1,a1) > max(x0,a0):
                                    if b1 <= y0: limits[1] = max(limits[1], math.ceil((b1+y0)/2))
                                    if b0 >= y1: limits[3] = min(limits[3], math.floor((b0+y1)/2))
                            padded.append((max(limits[0],x0-px),max(limits[1],y0-py),
                                           min(limits[2],x1+px),min(limits[3],y1+py)))
                        for index, b in enumerate(padded, 1):
                            bbox = (b[0]/sx, b[1]/sy, b[2]/sx, b[3]/sy)
                            name = f'{f.stem}__p{pnum:03d}__panel{index:02d}.pdf'
                            path = destination/name
                            if not args.audit_only:
                                crop_pdf(page, bbox, path, raster=image.crop(b) if args.rasterize else None, dpi=args.dpi)
                            # Crop-aware extraction: ordinary PDF readers may expose clipped text.
                            text = textpage.get_text_bounded(bbox[0], height-bbox[3], bbox[2], height-bbox[1])
                            page_record['panels'].append({'index': index,
                                'pdf': None if args.audit_only else str(path.relative_to(output_dir)),
                                'bbox_pt': [round(v,3) for v in bbox], 'text': text})
                        png = destination/f'{f.stem}__p{pnum:03d}__preview.png'
                        preview(image, area, padded, png)
                        page_record['preview'] = str(png.relative_to(output_dir))
                        textpage.close()
                        pp.close()
                        total_pages += 1
                        total_panels += len(padded)
                        print(f'{relative} page {pnum}/{len(reader.pages)}: {len(padded)} panels', flush=True)
                except Exception as exc:
                    page_record['status'] = 'error'
                    report['errors'].append({'file': str(relative), 'page': pnum, 'error': str(exc)})
                    print(f'ERROR {relative} page {pnum}: {exc}', file=sys.stderr, flush=True)
        except Exception as exc:
            report['errors'].append({'file': str(relative), 'error': str(exc)})
            print(f'ERROR {relative}: {exc}', file=sys.stderr, flush=True)
        # Save after each source; a long interrupted run retains its audit trail.
        report['totals'] = {'files': len(report['files']), 'pages_processed': total_pages, 'panels': total_panels}
        (output_dir/'manifest.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    report['totals'] = {'files': len(report['files']), 'pages_processed': total_pages, 'panels': total_panels}
    (output_dir/'manifest.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    print(f'Done: {total_pages} pages, {total_panels} panels, {len(report["errors"])} errors. Output: {output_dir}')
    return 1 if report['errors'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
