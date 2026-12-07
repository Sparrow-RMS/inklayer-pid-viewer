"""The harness agent's output/entities.json -> the pipeline's step 1 artifact.

The agent writes only what needs judgement (what each item is, its anchors,
symbol box, routes, connections). Everything exact is filled in here the way
step1/extract.py does it, so steps 2-4, the scorer and the viewer read the
result exactly like a pipeline run: tagBbox and `anchored` come from the text
layer, never from the model.
"""
from ..pipeline.geometry import bbox_from_points, clamp_bbox, union_bbox, union_bboxes
from ..pipeline.jobs import now_iso
from ..pipeline.step1.extract import LOW_CONFIDENCE
from ..pipeline.step1.extract import _resolve_connections as resolve_connections

NO_BOX = {'x': 0.0, 'y': 0.0, 'width': 0.0, 'height': 0.0}


def assemble_page(output, geometry, text_items, vector_segments, diagnostics):
    """One page of the step 1 artifact. Pure."""
    text_by_id = {t['id']: t for t in text_items}
    page_index = geometry['pageIndex']
    entities, invalid_total = [], 0
    for n, raw in enumerate(output.get('entities') or []):
        anchors = [t for t in dict.fromkeys(raw.get('textAnchorIds') or []) if t in text_by_id]
        invalid = [t for t in raw.get('textAnchorIds') or [] if t not in text_by_id]
        invalid_total += len(invalid)
        tag_bbox = union_bboxes(text_by_id[t]['bbox'] for t in anchors) if anchors else None
        routes = [r for r in map(_route, raw.get('routes') or []) if r] if raw.get('category') == 'line' else []
        symbol_bbox = _bbox(raw.get('symbolBbox'))
        if routes:
            symbol_bbox = union_bbox(bbox_from_points(p for r in routes for p in r), symbol_bbox)
        confidence = float(raw.get('confidence') or 0)
        entities.append({
            'id': f'p{page_index}-h{n + 1}',
            'agentId': raw.get('id'),
            'page': page_index,
            'category': raw.get('category'),
            'tag': raw.get('tag') or None,
            'type': raw.get('type') or '',
            'description': raw.get('description') or '',
            'attributes': raw.get('attributes') or [],
            'bbox': clamp_bbox(union_bbox(symbol_bbox, tag_bbox) or NO_BOX),
            'symbolBbox': symbol_bbox,
            'tagBbox': tag_bbox,
            'routes': routes,
            'anchored': bool(anchors),
            'textAnchorIds': anchors,
            'connectsTo': list(raw.get('connectsTo') or []),
            'resolvedConnections': [],
            'confidence': confidence,
            'sightings': 1,
            'sources': ['harness'],
            'flags': {'tagMismatch': False, 'invalidAnchors': invalid, 'conflictingTypes': False,
                      'lowConfidence': confidence < LOW_CONFIDENCE, 'synthesizedFromText': False},
        })
    # The agent refers to items by its own ids; map them to ours before resolving.
    by_agent = {e['agentId']: e['id'] for e in entities if e['agentId']}
    for e in entities:
        e['connectsTo'] = [by_agent.get(c, c) for c in e['connectsTo'] if by_agent.get(c, c) != e['id']]
    resolve_connections(entities)
    return {
        **geometry,
        'tiling': None,
        'drawingMeta': output.get('drawingMeta') or {},
        'entities': entities,
        'textItems': text_items,
        'vectorSegments': vector_segments,
        'diagnostics': {**diagnostics, 'source': 'harness', 'mergedEntities': len(entities), 'failedTiles': [],  # no tiles; the graph reads it
                        'invalidAnchors': invalid_total, 'agentNotes': output.get('notes') or ''},
    }


def assemble_document(page, file_name):
    return {
        'schemaVersion': 1,
        'step': 'step1-extract',
        'fileName': file_name,
        'pageCount': 1,
        'generatedAt': now_iso(),
        'pages': [page],
        'totals': {'entities': len(page['entities']), 'textItems': len(page['textItems']),
                   'vectorSegments': len(page['vectorSegments'])},
    }


def _bbox(b):
    """The agent's box, or None when it is missing or malformed (its output is untrusted)."""
    try:
        return clamp_bbox({k: float(b[k]) for k in ('x', 'y', 'width', 'height')})
    except (TypeError, KeyError, ValueError):
        return None


def _route(points):
    try:
        return [{'x': float(p['x']), 'y': float(p['y'])} for p in points]
    except (TypeError, KeyError, ValueError):
        return []
