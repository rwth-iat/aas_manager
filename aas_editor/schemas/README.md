# AAS schemas

`aas-3.1.json` (JSON schema) and `aas-3.1.xsd` (XML schema) are the schemas of the Asset Administration Shell metamodel 3.1 (IDTA-01001-3-1), release v3.1.2.
Source: https://github.com/admin-shell-io/aas-specs-metamodel, files `schemas/json/aas.json` and `schemas/xml/AAS.xsd` at tag `v3.1.2`.
They are published by the Industrial Digital Twin Association (IDTA) under the Creative Commons Attribution 4.0 license (CC BY 4.0).
The files are unchanged.
AAS Manager adapts them when loading, without changing their rules except one (single-letter idShorts): see `aas_editor/utils/json_check.py` and `aas_editor/utils/file_check.py`.
