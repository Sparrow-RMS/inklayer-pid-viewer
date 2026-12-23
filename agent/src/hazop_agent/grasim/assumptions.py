"""Everything about Grasim we read from its Swagger but never saw working. Fix it here once tried live."""
TENANT_NAME = 'Grasim'  # one deployment serves one client, so all its people share one organisation
PLACEHOLDER_DAYS = 90
TEXT_LIMIT = 2048
CLOSED_REVISIONS = {'Published', 'Superseded'}
REFUSED = {400, 404, 409, 413, 415, 422}  # this item was refused; anything else stops the push
# Fields the PATCH schemas mark required: sent with their current Grasim value when we did not change them.
PATCH_REQUIRED = {'node': ('nodeNumber', 'description', 'designIntent'), 'deviation': ('deviation',),
                  'cause': ('description',), 'recommendation': ('description', 'targetDate')}
# Where /hazops/{id}/detail nests each kind's children.
CHILDREN = {'node': 'hazopDeviations', 'deviation': 'hazopCauses', 'cause': 'hazopRecommendations'}
