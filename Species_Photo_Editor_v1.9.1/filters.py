"""Shared exclusions. Missing metadata is not positive evidence of exclusion."""

GROUPS = {
    'Life stage': {'2':'Adult', '3':'Teneral', '8':'Juvenile', '16':'Subimago',
                   '5':'Nymph', '4':'Pupa', '6':'Larva', '7':'Egg'},
    'Alive or dead': {'18':'Alive','19':'Dead','20':'Cannot be determined'},
    'Evidence of presence': {'24':'Organism','27':'Bone','35':'Construction',
        '23':'Feather','30':'Egg','29':'Gall','31':'Hair','32':'Leafmine',
        '28':'Molt','25':'Scat','26':'Track'},
}
DEFAULT = frozenset('4 5 6 7 8 16 19 23 25 26 27 28 29 30 31 32 35'.split())
SEX = {'Male':'11', 'Female':'10'}

MISSING = {'Life stage':'no_stage', 'Alive or dead':'no_vitality',
           'Evidence of presence':'no_evidence'}
ALL = frozenset(MISSING.values()).union(*GROUPS.values())

def settings(config):
    included = config.get('included_values')
    if isinstance(included, list):
        return ALL.difference(map(str, included))
    # Migrate the effective v1.7 choices, including disabled groups.
    selected = config.get('excluded_values')
    values = set(map(str, selected)) if isinstance(selected, list) else DEFAULT
    return frozenset(v for title, group in GROUPS.items()
                     if config.get('filter_'+title.split()[0].lower(), True)
                     for v in group if v in values)

def excludes(obs, blocked=DEFAULT, sex='Both'):
    values = set()
    for annotation in obs.get('annotations') or []:
        if isinstance(annotation, dict):
            nested = annotation.get('controlled_value')
            value = annotation.get('controlled_value_id')
            if value is None and isinstance(nested,dict):
                value = nested.get('id')
            if str(value) == '20' and str(annotation.get('controlled_attribute_id')) != '17':
                continue
            values.add(str(value))
    for title, group in GROUPS.items():
        if MISSING[title] in blocked and values.isdisjoint(group):
            return True
    return bool(values & blocked) or (sex in SEX and values & {'10','11'} != {SEX[sex]})
