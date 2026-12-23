"""Everything about Grasim we read from its Swagger but never saw working. Fix it here once tried live."""
TENANT_NAME = 'Grasim'  # one deployment serves one client, so all its people share one organisation
PLACEHOLDER_DAYS = 90
TEXT_LIMIT = 2048
# Our guide word -> theirs, used only when their parameter lacks ours (their Pressure has High and Low).
GUIDEWORD_ALIASES = {'more': 'high', 'less': 'low'}
CLOSED_REVISIONS = {'Published', 'Superseded'}
REFUSED = {400, 404, 409, 413, 415, 422}  # this item was refused; anything else stops the push
# Fields the PATCH schemas mark required: sent with their current Grasim value when we did not change them.
PATCH_REQUIRED = {'node': ('nodeNumber', 'description', 'designIntent'), 'deviation': ('deviation',),
                  'cause': ('description',), 'recommendation': ('description', 'targetDate')}
# Grasim writes a deviation's text again when one of these changes and no text is sent with it.
REBUILDS = {'hazopParameterId', 'hazopGuidewordId', 'description'}
# Where /hazops/{id}/detail nests each kind's children.
CHILDREN = {'node': 'hazopDeviations', 'deviation': 'hazopCauses', 'cause': 'hazopRecommendations'}
# The fields we send, per kind.
FIELDS = {'node': ('nodeNumber', 'description', 'designIntent'),
          'deviation': ('hazopParameterId', 'hazopGuidewordId', 'description', 'isNfh', 'deviation'),
          'cause': ('description', 'consequences', 'existingSafeguards', 'severity', 'probability'),
          'recommendation': ('description', 'targetDate', 'residualSeverity', 'residualProbability', 'responsibleUserId', 'remarks')}
# /detail and create answers give these ids as objects.
REFS = {'hazopParameterId': 'hazopParameter', 'hazopGuidewordId': 'hazopGuideword', 'responsibleUserId': 'responsibleUser'}
# A row carrying one of these has something a copy or a delete would lose (a CAPA, an updated risk, a reference).
KEPT = ('capa', 'appliedTimestamp', 'referToDeviation', 'isRiskUpdated')
