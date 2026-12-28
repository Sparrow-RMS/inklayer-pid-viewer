"""Match explicitly scoped answers against questions in the same review."""
import hashlib
import json

SCOPE_FIELDS = ('need', 'dataBlock', 'source', 'mode')


def version(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def scope_fields(raw):
    if not isinstance(raw, dict) or not all(isinstance(raw.get(key), str) for key in SCOPE_FIELDS):
        return None
    fields = {key: raw[key].strip() for key in SCOPE_FIELDS}
    if fields['need'] and fields['dataBlock'] and fields['mode']:
        return fields
    return None


def target_ids(scope):
    return {target['id'] for target in scope['targets']}


def validate_answer_scope(question, answer, raw):
    if not question or not answer.strip():
        raise ValueError('A scoped answer needs a current question and answer text')
    source = raw['source'].strip()
    mode = raw['mode'].strip()
    targets = set(raw['targetIds'])
    if not source or question['source'] not in ('', source) or mode != question['mode']:
        raise ValueError('Confirm the source document and revision and the operating mode for this question')
    if not targets or not targets <= target_ids(question):
        raise ValueError('Choose at least one target covered by this question')
    return {'source': source, 'mode': mode, 'targetIds': sorted(targets)}


def candidate(donor, recipient):
    given, requested = donor.get('_questionScope'), recipient.get('_questionScope')
    attested = donor.get('answerScope')
    revision = donor.get('_answerScopeVersion')
    if (donor['id'] == recipient['id'] or not given or not requested or not requested['source']
            or not attested or not revision or donor.get('reusedFrom') or donor.get('dontKnow')
            or donor.get('reuseNeedsReview') or not donor['answer'].strip()
            or donor.get('_answerScopeId') != given['id']):
        return None
    if (given['need'], given['dataBlock'], attested['source'], attested['mode']) != tuple(
            requested[key] for key in SCOPE_FIELDS):
        return None
    targets = target_ids(requested)
    if not targets <= set(attested['targetIds']):
        return None
    token = version(donor['id'], revision, donor['answer'], attested, given['id'], recipient['id'], requested['id'])
    return {'fromQuestionId': donor['id'],
            'version': token,
            'answer': donor['answer'],
            'scope': {'source': attested['source'], 'mode': attested['mode'], 'targetIds': sorted(targets)}}
