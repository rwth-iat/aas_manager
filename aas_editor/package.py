#  Copyright (C) 2021  Igor Garmaev, garmaev@gmx.net
#
#  This program is made available under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
#  without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
#
#  A copy of the GNU General Public License is available at http://www.gnu.org/licenses/

import hashlib
import io
import json
import logging
import os
import re
import shutil
import threading
import dataclasses
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import quote
from weakref import WeakSet
from typing import List, Union, Iterable, Optional
import mimetypes

import pyecma376_2
from pyecma376_2.package_model import normalize_part_name

from basyx.aas.adapter.aasx import DictSupplementaryFileContainer, AASXReader, AASXWriter, \
    RELATIONSHIP_TYPE_AAS_SUPL
from basyx.aas.adapter.json import AASToJsonEncoder, write_aas_json_file, \
    read_aas_json_file_into
from basyx.aas.adapter.xml import write_aas_xml_file, read_aas_xml_file_into, \
    xml_deserialization
from basyx.aas.util import traversal
from basyx.aas.model import AssetAdministrationShell, Submodel, ConceptDescription, \
    Identifiable, SetIdentifiableStore, Key, ModelReference, File, SpecificAssetId, \
    ValueReferencePair

from aas_editor.settings.defaults import DEFAULT_COMPLETIONS
from aas_editor.settings.app_settings import AppSettings
from aas_editor.utils.recovery import delete_recovery_file

_basyxPairToJson = AASToJsonEncoder._value_reference_pair_to_json.__func__


def _pairToJson(cls: type, pair: ValueReferencePair) -> dict:
    """basyx writes "valueId": null for a pair without one and cannot read it back."""
    data = _basyxPairToJson(cls, pair)
    if data["valueId"] is None:
        del data["valueId"]
    return data


AASToJsonEncoder._value_reference_pair_to_json = classmethod(_pairToJson)

_basyxAssetIdFromXml = \
    xml_deserialization.AASFromXmlDecoder.construct_specific_asset_id.__func__


def _assetIdFromXml(cls: type, element: object, **kwargs: object) -> SpecificAssetId:
    """basyx skips the supplementalSemanticIds of a specificAssetId."""
    assetId = _basyxAssetIdFromXml(cls, element, **kwargs)
    ns = xml_deserialization.NS_AAS
    supplementalIds = element.find(f"{ns}supplementalSemanticIds")
    if supplementalIds is not None:
        assetId.supplemental_semantic_id.extend(
            xml_deserialization._child_construct_multiple(
                supplementalIds, f"{ns}reference", cls.construct_reference,
                cls.failsafe))
    return assetId


xml_deserialization.AASFromXmlDecoder.construct_specific_asset_id = \
    classmethod(_assetIdFromXml)


@dataclass
class DroppedObject:
    """An object the tolerant reader skipped: it is not in the package."""
    type: str
    idShort: Optional[str]
    line: Optional[int]
    reason: str

    def text(self) -> str:
        line = f"Line {self.line}: " if self.line else ""
        name = f" '{self.idShort}'" if self.idShort else ""
        return f"{line}{self.type}{name}: {self.reason}"


class _DroppedCollector(logging.Handler):
    """Collects what basyx skips while reading tolerantly, in this thread only:
    several files may be read at the same time."""
    XML = re.compile(r"(?P<reason>.*?)\s*-> Failed to construct (?:\w+:)?(?P<type>\w+) "
                     r"on line (?P<line>\d+)", re.S)
    JSON = re.compile(r"Error while trying to convert JSON object into (?P<type>\w+): "
                      r"(?P<reason>.*?) >>> (?P<data>.*)", re.S)

    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.thread = threading.get_ident()
        self.dropped: List[DroppedObject] = []

    def emit(self, record: logging.LogRecord) -> None:
        if record.thread != self.thread:
            return
        message = record.getMessage()
        if message.startswith("Expected a "):
            return  # follows the error of the same object
        if message.startswith("Skipping supplementary file "):
            return  # the File element stays; saving names the missing file
        match = self.XML.match(message)
        if match:
            self.dropped.append(DroppedObject(match["type"], None, int(match["line"]),
                                              self._reason(match["reason"])))
            return
        match = self.JSON.match(message)
        if match:
            idShort = re.search(r"'idShort': '([^']*)'", match["data"])
            self.dropped.append(DroppedObject(match["type"], idShort and idShort[1],
                                              None, self._reason(match["reason"])))
            return
        self.dropped.append(DroppedObject("Object", None, None, message[:300]))

    @staticmethod
    def _reason(reason: str) -> str:
        reason = re.sub(r"^\w+(Error|Violation|Exception): ", "", reason.strip())
        return reason.splitlines()[0][:300] if reason else "unknown reason"


def validPartName(name: str) -> str:
    """The name as an AASX part name allows it; a valid name stays as it is.

    pyecma376_2 refuses to write others: umlauts, '#', '[', a dot at the end...
    """
    name = re.sub("%(?=2f|5c)", "%25", name, flags=re.I)
    name = quote(name, safe="/-._~%:@!$&'()*+,;= ")
    name = re.sub(r"\.(?=/|$)", "%2E", name)
    return "/" + "/".join(part for part in name.split("/") if part)


class PackageFiles(DictSupplementaryFileContainer):
    """Embedded files under names that can be written into an AASX.

    Part names are case-insensitive there: a file whose name differs only in case
    gets a new name, else one of both would be lost on saving.
    """

    def __init__(self) -> None:
        super().__init__()
        self._parts: dict[str, str] = {}  # normalized part name -> name
        self.handles: WeakSet[StoredFile] = WeakSet()  # the objects of its files

    def nameOfPart(self, name: str) -> Optional[str]:
        """The stored name of an AASX part, however its name is written."""
        stored = self._parts.get(normalize_part_name(name))
        return stored if stored in self else None

    def unusedName(self, name: str) -> str:
        """The name, numbered if there is such a file, also with the same content:
        basyx would merge both, and deleting one would delete the other."""
        name = newName = validPartName(name)
        number = 1
        while self.nameOfPart(newName) is not None:
            newName = self._append_counter(name, number)
            number += 1
        return newName

    def rename_file(self, old_name: str, new_name: str) -> str:
        if self.nameOfPart(validPartName(new_name)) not in (None, old_name):
            new_name = self.unusedName(new_name)
        new_name = super().rename_file(old_name, new_name)
        for file in self.handles:  # a deleted one has left to another store
            if file._fileStore is self and file._name == old_name:
                file._name = new_name
        return new_name

    def _assign_unique_name(self, name: str, sha: bytes, content_type: str) -> str:
        name = newName = validPartName(name)
        number = 1
        while (taken := self.nameOfPart(newName)) is not None:
            if self._name_map[taken] == (sha, content_type):
                return taken
            newName = self._append_counter(name, number)
            number += 1
        self._parts[normalize_part_name(newName)] = newName
        return super()._assign_unique_name(newName, sha, content_type)


class _OrderedSet(dict):
    """What basyx's SetIdentifiableStore needs of a set, in order of adding."""
    def add(self, obj: Identifiable) -> None:
        self[obj] = None

    def discard(self, obj: Identifiable) -> None:
        self.pop(obj, None)

    remove = dict.__delitem__


class Package:
    def __init__(self, file: Union[str, Path] = "", failsafe=False):
        """:raise TypeError if file has wrong file type"""
        self.objStore = SetIdentifiableStore()
        # basyx's set iterates by memory address: other tree rows at each start
        # shortcut: private attribute, until basyx has a store that keeps the order
        self.objStore._backend = _OrderedSet()
        self.fileStore = PackageFiles()
        self.file = file
        self.failsafe = failsafe  # opened tolerantly
        # What tolerant reading skipped: missing here, lost when saving over the file
        self.dropped: List[DroppedObject] = []
        self.droppedFrom: Path = self.file  # still holds them, also after a Save As
        self.coreProperties = None  # OPC metadata of an AASX (creator, dates...)
        self.thumbnail = None  # (part name, bytes, content type) of an AASX
        self.recoveries: set[Path] = set()  # written or restored from
        if file:
            self._read(failsafe)
        ids = DEFAULT_COMPLETIONS[Key]["value"]
        known = set(ids)  # a list lookup per object is quadratic for big files
        ids.extend(obj.id for obj in self.objStore if obj.id not in known)
        self._changed = False
        self.onChanged = None  # called when changed flips, e.g. to mark the tree row

    def __getstate__(self) -> dict:
        # Copies (copy/paste of a file row) are not in the tree: no hook to the model
        state = self.__dict__.copy()
        state["onChanged"] = None
        state["recoveries"] = set()  # a copy does not own the original's
        return state

    @property
    def file(self):
        return self._file

    @file.setter
    def file(self, file):
        self._file = Path(file).absolute()

    @property
    def changed(self) -> bool:
        """True if the package holds modifications which are not written to its file yet."""
        return self._changed

    @changed.setter
    def changed(self, value: bool):
        if self._changed != bool(value):
            self._changed = bool(value)
            if self.onChanged is not None:
                self.onChanged(self)

    @property
    def writeJsonInAasx(self):
        return AppSettings.WRITE_JSON_IN_AASX.value()

    @property
    def writePrettyJson(self):
        return AppSettings.WRITE_PRETTY_JSON.value()

    @property
    def sortKeysInJson(self):
        return AppSettings.SORT_KEYS_IN_JSON.value()

    @property
    def allSubmodelRefsToAas(self):
        return AppSettings.ALL_SUBMODEL_REFS_TO_AAS.value()

    def __str__(self):
        return self.name

    def __repr__(self):
        return self.file.as_posix()

    def _read(self, failsafe):
        if not failsafe:
            self._readFile(failsafe)
            return
        collector = _DroppedCollector()
        logging.getLogger("basyx").addHandler(collector)
        try:
            self._readFile(failsafe)
        finally:
            logging.getLogger("basyx").removeHandler(collector)
        self.dropped = collector.dropped
        self.droppedFrom = self.file

    def _readFile(self, failsafe: bool) -> None:
        fileType = self.file.suffix.lower().strip()
        if fileType == ".xml":
            read_aas_xml_file_into(self.objStore, self.file, failsafe=failsafe)
        elif fileType == ".json":
            read_aas_json_file_into(self.objStore, self.file, failsafe=failsafe)
        elif fileType == ".aasx":
            with AASXReader(self.file.as_posix(), failsafe=failsafe) as reader:
                reader.read_into(self.objStore, self.fileStore)
                self._readUnreferencedFiles(reader.reader)
                self._readMetadata(reader)
        else:
            raise TypeError("Wrong file type:", self.file.suffix)

    def _readUnreferencedFiles(self, package: pyecma376_2.ZipPackageReader) -> None:
        """Files of the AAS parts that no element refers to: basyx skips them."""
        def related(source: str, *types: str) -> list[str]:
            # The end only: older files write other relationship URLs
            return [part for type_, parts
                    in package.get_related_parts_by_type(source).items()
                    if type_.rsplit("/", 1)[-1] in types for part in parts]

        for origin in related("/", "aasx-origin"):
            for spec in related(origin, "aas-spec"):
                for source in [spec, *related(spec, "aas-spec-split")]:
                    for name in related(source, "aas-suppl"):
                        if self.fileStore.nameOfPart(name) is not None:
                            continue
                        try:
                            with package.open_part(name) as part:
                                self.fileStore.add_file(
                                    name, part, package.get_content_type(name))
                        except Exception:  # e.g. the part is missing or damaged
                            logging.warning(f"Embedded file unreadable, not kept: "
                                            f"{name}", exc_info=True)

    def _readMetadata(self, reader: AASXReader) -> None:
        """Package metadata and thumbnail, written back on save; optional extras."""
        try:
            self.coreProperties = reader.get_core_properties()
        except Exception:  # e.g. a year-only date, which pyecma376_2 cannot read
            logging.warning(
                f"Package metadata unreadable, not kept: {self.file}", exc_info=True
            )
        try:
            thumbnails = reader.reader.get_related_parts_by_type().get(
                pyecma376_2.RELATIONSHIP_TYPE_THUMBNAIL, [])
            if thumbnails:
                self.thumbnail = (thumbnails[0], reader.get_thumbnail(),
                                  reader.reader.get_content_type(thumbnails[0]))
        except Exception:  # e.g. the relationship points to a missing part
            logging.warning(
                f"Package thumbnail unreadable, not kept: {self.file}", exc_info=True
            )

    def write(self, file: str = None):
        # With several shells it is unknown which submodel belongs to which shell
        if self.allSubmodelRefsToAas and self.numOfShells == 1:
            self.all_submodels_to_aas()
        target = Path(file).absolute() if file else self.file
        # Through a link: rewrite the file it points at, keep the link
        real = target.resolve()
        if real.exists() and not os.access(real, os.W_OK):
            raise PermissionError(f"File is read-only: {real}")

        fileType = target.suffix.lower().strip()
        if fileType == ".aasx":
            referenced = self._referencedFiles()
            missing = self.missingSupplementaryFiles()
            if missing:
                raise ValueError(
                    f"Files referenced but not in the package (the AASX could not be "
                    f"opened again), add them or change the references: "
                    f"{', '.join(missing)}")
        # Temp file first: a write that fails halfway must not destroy the existing file.
        tmp_path = real.with_name(f"{real.name}.tmp")
        try:
            if fileType == ".xml":
                # The file must be opened in binary mode! The XML writer will handle
                # character encoding internally.
                with open(tmp_path, 'wb') as xml_file:
                    write_aas_xml_file(xml_file, self.objStore)
            elif fileType == ".json":
                with open(tmp_path, "w", encoding='utf-8') as fileIO:
                    indent = 2 if self.writePrettyJson else None
                    sort_keys = True if self.sortKeysInJson else False
                    write_aas_json_file(fileIO, self.objStore, indent=indent, sort_keys=sort_keys)

            elif fileType == ".aasx":
                with AASXWriter(tmp_path.as_posix()) as writer:
                    # basyx writes only the files that elements refer to
                    others = [name for name in self.fileStore if name not in referenced]
                    writer.write_all_aas_objects(
                        f"/aasx/data.{'json' if self.writeJsonInAasx else 'xml'}",
                        self.objStore, self.fileStore, self.writeJsonInAasx,
                        additional_relationships=[
                            pyecma376_2.OPCRelationship(
                                f"other{i}", RELATIONSHIP_TYPE_AAS_SUPL,
                                name.replace(" ", "%20"),
                                pyecma376_2.OPCTargetMode.INTERNAL)
                            for i, name in enumerate(others)])
                    for name in others:
                        with writer.writer.open_part(
                                name, self.fileStore.get_content_type(name)) as part:
                            self.fileStore.write_file(name, part)
                    properties = self.coreProperties or pyecma376_2.OPCCoreProperties()
                    properties.modified = datetime.now()
                    writer.write_core_properties(properties)
                    if self.thumbnail:
                        name = self.thumbnail[0]
                        if self.fileStore.nameOfPart(name) is not None:
                            # Also an embedded file, already written:
                            # only relate it.
                            # shortcut: private attribute of basyx's writer,
                            # until it has an API
                            writer._thumbnail_part = name
                        else:
                            writer.write_thumbnail(*self.thumbnail)
            else:
                raise TypeError("Wrong file type:", target.suffix)
            if real.exists():
                shutil.copymode(real, tmp_path)
            os.replace(tmp_path, real)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise
        self.file = target

    def missingSupplementaryFiles(self) -> list[str]:
        """Local files referenced by File elements or thumbnails, but not stored."""
        return sorted(name for name in self._referencedFiles()
                      if name not in self.fileStore)

    def _referencedFiles(self) -> set[str]:
        """Local files referenced by File elements or thumbnails."""
        names = []
        for shell in self.shells:
            thumbnail = shell.asset_information.default_thumbnail
            if thumbnail and thumbnail.path:
                names.append(thumbnail.path)
        for submodel in self.submodels:
            names.extend(element.value for element in traversal.walk_submodel(submodel)
                         if isinstance(element, File) and element.value)
        # Same rule as the AASX writer: absolute and network URIs are not local
        return {name for name in names
                if not name.startswith("//") and ":" not in name.split("/")[0]}

    def _recovery_stem(self, writer: str) -> str:
        # Per writer: instances editing the same file keep their own recovery
        stem = hashlib.sha256(self.file.as_posix().encode()).hexdigest()[:12]
        return f"{stem}-{writer}" if writer else stem

    def write_recovery(self, recovery_dir: Path, writer: str = "") -> Path:
        """writer: the instance writing it, while it runs its entries are in use"""
        recovery_dir.mkdir(parents=True, exist_ok=True)
        original_file = self._file
        stem = self._recovery_stem(writer)
        rec_path = recovery_dir / f"{stem}.json"
        meta_path = recovery_dir / f"{stem}.meta.json"
        tmp_path = recovery_dir / f"{stem}.tmp.json"

        # Recovery holds only the object store, always as JSON: this skips the AASX
        # zip and its supplementary files, keeping periodic writes cheap. Supplementary
        # file edits are not captured; restore reloads them from the original file.
        # Temp file first: a write that fails halfway must not replace a complete
        # recovery file with a truncated one.
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                write_aas_json_file(f, self.objStore)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise
        try:
            os.replace(tmp_path, rec_path)
        except Exception:
            # e.g. cross-device or permission error: do not leave the temp write behind
            tmp_path.unlink(missing_ok=True)
            raise

        # Meta is written last: find_recovery_files() only offers entries with a
        # meta file, so an incomplete recovery is never presented for restoring.
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump({
                "original_path": original_file.as_posix(),
                "recovery_filename": rec_path.name,
                "writer": writer,
                # Saving the restored package over the original must still warn
                "dropped": [dataclasses.asdict(d) for d in self.dropped],
                "dropped_from": self.droppedFrom.as_posix(),
            }, f)
        self.recoveries.add(rec_path)
        return rec_path

    def delete_recovery(self) -> None:
        """Delete the recovery files of this package, whatever file it had then."""
        for rec in self.recoveries:
            delete_recovery_file(rec)
        self.recoveries.clear()

    @classmethod
    def restore_from_recovery(cls, recovery_json: Path, original_path: Path) -> "Package":
        """Build a package from a JSON recovery file, targeting its original file.

        The recovered object store is paired with the supplementary files of the
        original AASX on disk, so a later save rebuilds the complete AASX. If the
        original is missing, its supplementary files cannot be recovered.
        """
        pack = cls(recovery_json)
        pack.file = original_path
        pack.recoveries.add(recovery_json)  # deleted once the package is saved
        meta = recovery_json.with_name(f"{recovery_json.stem}.meta.json")
        if meta.exists():
            metaData = json.loads(meta.read_text(encoding="utf-8"))
            pack.dropped = [DroppedObject(**d) for d in metaData.get("dropped", [])]
            pack.droppedFrom = Path(metaData.get("dropped_from", pack.file))
        if pack.file.suffix.lower() == ".aasx":
            if pack.file.exists():
                # Its files, metadata and thumbnail; tolerant: it may be the broken file
                try:
                    original = cls(pack.file, failsafe=True)
                except Exception:  # not readable at all: the objects still are
                    logging.warning(f"Original AASX unreadable, supplementary files "
                                    f"not recovered: {pack.file}", exc_info=True)
                    return pack
                pack.fileStore = original.fileStore
                pack.coreProperties, pack.thumbnail = (
                    original.coreProperties,
                    original.thumbnail,
                )
            else:
                logging.warning("Original AASX missing, supplementary files not recovered: %s", pack.file)
        return pack

    def all_submodels_to_aas(self):
        """Add references of all existing submodels to submodel attribute of existing AAS."""
        #TODO: fix if pyi40aas changes
        for shell in self.shells:
            for submodel in self.submodels:
                reference = ModelReference.from_referable(submodel)
                if shell.submodel is None:
                    shell.submodel = set()
                shell.submodel.add(reference)
            break

    @property
    def name(self):
        return self.file.name

    @name.setter
    def name(self, name):
        self.file = self.file.parent.joinpath(name)

    @property
    def shells(self) -> Iterable[AssetAdministrationShell]:
        return self._iter_objects(AssetAdministrationShell)

    @property
    def submodels(self) -> Iterable[Submodel]:
        return self._iter_objects(Submodel)

    @property
    def concept_descriptions(self) -> Iterable[ConceptDescription]:
        return self._iter_objects(ConceptDescription)

    def _iter_objects(self, objtype):
        for obj in self.objStore:
            if isinstance(obj, objtype):
                yield obj

    @property
    def files(self):
        for file in self.fileStore:
            yield file

    def add(self, obj):
        if isinstance(obj, StoredFile):
            newName = self.fileStore.add_file(self.fileStore.unusedName(obj.name),
                                              obj.file(), obj.mime_type)
            obj.setFileStore(newName, self.fileStore)
        else:
            self.objStore.add(obj)

    def discard(self, obj):
        self.objStore.discard(obj)

    @property
    def numOfShells(self) -> int:
        return len(tuple(self.shells))

    @property
    def numOfSubmodels(self) -> int:
        return len(tuple(self.submodels))

    @property
    def numOfConceptDescriptions(self) -> int:
        return len(tuple(self.concept_descriptions))


class StoredFile:
    def __init__(self, name: Optional[str] = None, fileStore: Optional[DictSupplementaryFileContainer] = None,
                 filePath: Optional[str] = None):
        if filePath:
            self._filePath = Path(filePath).absolute()
        else:
            self._filePath = filePath

        self.setFileStore(name, fileStore)

    def savedInStore(self) -> bool:
        return True if isinstance(self._fileStore, DictSupplementaryFileContainer) else False

    @property
    def name(self):
        if self.savedInStore():
            return self._name
        else:
            return f"/{self._filePath.name}"

    @name.setter
    def name(self, new_name: str):
        if not isinstance(new_name, str) or new_name.strip("/ ") == "":
            raise TypeError("new name must be a non-empty string")

        if not self.savedInStore():  # never rename the user's own file on disk
            raise ValueError("Only files in a package can be renamed")
        self._name = self._fileStore.rename_file(self.name, new_name)

    @property
    def mime_type(self) -> str:
        if self.savedInStore():
            return self._fileStore.get_content_type(self.name)
        else:
            mimetypes.init()
            mime_type = mimetypes.guess_type(self._filePath)[0]
            if mime_type is None:
                mime_type = "application/octet-stream"
            return mime_type

    @property
    def value(self) -> bytes:
        return self.file().getvalue()

    def file(self) -> io.BytesIO:
        if self.savedInStore():
            file_content = io.BytesIO()
            self._fileStore.write_file(self.name, file_content)
            file_content.seek(0)  # read from the start, e.g. by add_file
        else:
            with open(self._filePath, "rb") as f:
                file_content = io.BytesIO(f.read())
        return file_content

    def setFileStore(self, name: str, fileStore: DictSupplementaryFileContainer):
        if name is None or isinstance(name, str):
            self._name = name
        else:
            raise TypeError("arg 1 must be of type str or None")

        if fileStore is None or isinstance(fileStore, DictSupplementaryFileContainer):
            self._fileStore = fileStore
            if isinstance(fileStore, PackageFiles):
                fileStore.handles.add(self)
        else:
            raise TypeError("arg 2 must be of type DictSupplementaryFileContainer or None")


# Register Package and StoredFile into aas_settings after both classes are fully defined.
# Imported here to break the circular dependency: package → settings → aas_settings → package.
import aas_editor.settings.package_settings  # noqa: F401
