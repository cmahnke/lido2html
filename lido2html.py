#!/usr/bin/env python3
"""
LIDO XML to HTML Converter for Vector Databases
Converts LIDO XML records into semantically structured HTML
optimized for embedding and vector database ingestion.

Supports:
- Single LIDO records (XML files)
- Multiple records separated by '---'
- OAI-PMH wrapped collections
- Directory input → multiple HTML files (mirrored structure)
- Directory input → single combined HTML file (chunked if size exceeded)

> AI-generated with Claude by Anthropic. Review before production use.
"""

import re
import sys
import argparse
import logging
from pathlib import Path
from xml.etree import ElementTree as ET
from dataclasses import dataclass, field
from typing import Optional
from html import escape
from concurrent.futures import ThreadPoolExecutor, as_completed


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
NS = {
    "lido": "http://www.lido-schema.org",
    "gml":  "http://www.opengis.net/gml",
    "xsi":  "http://www.w3.org/2001/XMLSchema-instance",
    "oai":  "http://www.openarchives.org/OAI/2.0/",
}

_GML_NS   = "http://www.opengis.net/gml"
_LIDO_NS  = "http://www.lido-schema.org"
_XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"

_REPR_PROVIDED = {"provided_representation", "lido00463", "lido00464"}
_REPR_PREVIEW  = {"preview_representation",  "lido00465"}

_RECINFO_ORIGINAL = "lido00471"
_RECINFO_HARVEST  = "lido00470"


# ---------------------------------------------------------------------------
# Shared CSS
# ---------------------------------------------------------------------------
_CSS = """
    body {
        font-family: sans-serif;
        max-width: 960px;
        margin: 2rem auto;
        padding: 0 1rem;
        color: #222;
        line-height: 1.5;
    }
    article {
        border: 1px solid #ddd;
        border-radius: 6px;
        padding: 1.5rem;
        margin-bottom: 2.5rem;
    }
    h1 { font-size: 1.4rem; margin-bottom: .5rem; }
    h2 {
        font-size: 1rem;
        border-bottom: 1px solid #eee;
        padding-bottom: .2rem;
        margin-top: 1.5rem;
        color: #444;
        text-transform: uppercase;
        letter-spacing: .03em;
    }
    p  { margin: .4rem 0; }
    ul { margin: .25rem 0; padding-left: 1.25rem; }
    .tag {
        display: inline-block;
        font-size: .75rem;
        background: #f0f0f0;
        border-radius: 3px;
        padding: .1rem .35rem;
        margin: .1rem .1rem .1rem 0;
        color: #555;
    }
    .event-block {
        background: #f9f9f9;
        border-left: 3px solid #ccc;
        padding: .4rem .75rem;
        margin: .4rem 0;
    }
    .images {
        display: flex;
        flex-wrap: wrap;
        gap: 1rem;
        margin-top: .5rem;
    }
    figure { margin: 0; text-align: center; }
    figure img {
        max-width: 180px;
        border: 1px solid #ccc;
        border-radius: 4px;
    }
    figcaption { font-size: .75rem; color: #666; margin-top: .2rem; }
    a { color: #1a73e8; }
    .source-note { font-size: .8rem; color: #888; font-style: italic; }
    .warn { font-size: .75rem; color: #b00; }
"""


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------
@dataclass
class ConceptRef:
    term:     str = ""
    uri:      str = ""
    language: str = ""


@dataclass
class PlaceRef:
    display:          str = ""
    preferred:        str = ""
    alternate:        list[str] = field(default_factory=list)
    uri:              str = ""
    geo:              str = ""
    political_entity: str = ""


@dataclass
class Measurement:
    type_en: str = ""
    type_de: str = ""
    unit:    str = ""
    value:   str = ""
    display: str = ""


@dataclass
class EventActor:
    display:    str = ""
    name:       str = ""
    role:       str = ""
    role_uri:   str = ""
    actor_id:   str = ""
    actor_type: str = ""


@dataclass
class Event:
    event_type:     str = ""
    event_type_uri: str = ""
    display_date:   str = ""
    earliest:       str = ""
    latest:         str = ""
    date_estimated: bool = False
    place:          PlaceRef = field(default_factory=PlaceRef)
    actors:         list[EventActor] = field(default_factory=list)
    materials:      list[ConceptRef] = field(default_factory=list)
    techniques:     list[ConceptRef] = field(default_factory=list)
    descriptions:   list[str]        = field(default_factory=list)


@dataclass
class Resource:
    resource_id:     str = ""
    source:          str = ""
    sort_order:      int = 0
    full_url:        str = ""
    preview_url:     str = ""
    resource_type:   str = ""
    perspective:     str = ""
    perspective_uri: str = ""
    date_taken:      str = ""
    license:         str = ""
    license_uri:     str = ""
    rights_holder:   str = ""
    width:           str = ""
    height:          str = ""


@dataclass
class RelatedWork:
    display:          str = ""
    url:              str = ""
    object_id:        str = ""
    object_id_source: str = ""
    title_note:       str = ""
    description_note: str = ""
    relation_type:    str = ""


@dataclass
class LidoRecord:
    # Identifiers
    rec_id:           str = ""
    published_ids:    list[str] = field(default_factory=list)
    work_id:          str = ""
    work_id_type:     str = ""

    # Classification
    category:         str = ""
    category_uri:     str = ""
    object_type:      str = ""
    object_type_uri:  str = ""

    # classifications: (type, term, uri)
    classifications:  list[tuple[str, str, str]] = field(default_factory=list)

    # Identification
    titles:           list[tuple[int, str]] = field(default_factory=list)
    title:            str = ""
    language:         str = "de"

    # inscriptions: (type, transcription, description)
    inscriptions:     list[tuple[str, str, str]] = field(default_factory=list)

    # Repository
    repository_name:  str = ""
    repository_uri:   str = ""
    repository_url:   str = ""
    repository_loc:   str = ""
    geo_point:        str = ""
    city:             str = ""
    city_uri:         str = ""

    # descriptions: (type, text, source)
    descriptions:     list[tuple[str, str, str]] = field(default_factory=list)

    # Measurements
    measurements:     list[Measurement] = field(default_factory=list)

    # Events
    events:           list[Event] = field(default_factory=list)

    # Related works
    related_works:    list[RelatedWork] = field(default_factory=list)

    # Administrative
    record_source:     str = ""
    record_source_url: str = ""
    record_type:       str = ""
    license:           str = ""
    license_uri:       str = ""
    rights_holder:     str = ""
    rights_holder_uri: str = ""

    # Dates from original source system (lido00471)
    created:           str = ""
    modified:          str = ""
    record_info_link:  str = ""

    # Dates from harvest/aggregator (lido00470)
    harvested:         str = ""
    harvest_link:      str = ""

    # Resources
    resources:         list[Resource] = field(default_factory=list)

    # Internal
    source_file:       str = ""
    parse_warnings:    list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# GML helper
# ---------------------------------------------------------------------------
def _extract_gml_pos(parent: ET.Element) -> str:
    """
    Extract the first gml:pos value, tolerating both namespace styles:
      Style A (prefixed):   <gml:Point xmlns:gml="…"><gml:pos>x y</gml:pos>
      Style B (default ns): <Point xmlns="…"><pos>x y</pos>
    """
    el = parent.find("gml:Point/gml:pos", NS)
    if el is not None and el.text:
        return el.text.strip()
    ns = f"{{{_GML_NS}}}"
    for point in parent.iter(f"{ns}Point"):
        pos = point.find(f"{ns}pos")
        if pos is not None and pos.text:
            return pos.text.strip()
        coords = point.find(f"{ns}coordinates")
        if coords is not None and coords.text:
            return coords.text.strip()
    return ""


# ---------------------------------------------------------------------------
# Representation-type classifier
# ---------------------------------------------------------------------------
def _repr_kind(type_attr: str) -> str:
    local = type_attr.rsplit("/", 1)[-1].lower()
    if local in _REPR_PROVIDED: return "provided"
    if local in _REPR_PREVIEW:  return "preview"
    if "provided" in type_attr: return "provided"
    if "preview"  in type_attr: return "preview"
    return ""


def _recinfo_kind(type_attr: str) -> str:
    local = type_attr.rsplit("/", 1)[-1].lower()
    if local == _RECINFO_ORIGINAL: return "original"
    if local == _RECINFO_HARVEST:  return "harvest"
    return ""


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------
class LidoParser:
    """Parses a single <lido:lido> ElementTree element into a LidoRecord."""

    def __init__(self, element: ET.Element):
        self.root   = element
        self.record = LidoRecord()

    def _find(self, path: str, root: ET.Element = None) -> Optional[ET.Element]:
        base = root if root is not None else self.root
        return base.find(path, NS)

    def _findall(self, path: str, root: ET.Element = None) -> list[ET.Element]:
        base = root if root is not None else self.root
        return base.findall(path, NS)

    @staticmethod
    def _text(el: Optional[ET.Element]) -> str:
        return (el.text or "").strip() if el is not None else ""

    def _first_text(self, path: str, root: ET.Element = None) -> str:
        return self._text(self._find(path, root))

    @staticmethod
    def _lido_attr(el: ET.Element, local: str) -> str:
        return (
            el.get(f"{{{_LIDO_NS}}}{local}") or el.get(local) or ""
        ).strip()

    def _warn(self, msg: str):
        self.record.parse_warnings.append(msg)
        log.debug(
            "LIDO parse warning [%s]: %s", self.record.rec_id or "?", msg
        )

    # -- place helper --------------------------------------------------------

    def _place_ref(self, place_el: ET.Element) -> PlaceRef:
        p = PlaceRef()
        p.uri              = self._first_text("lido:placeID", place_el)
        p.political_entity = self._lido_attr(place_el, "politicalEntity")
        for app in self._findall(
            "lido:namePlaceSet/lido:appellationValue", place_el
        ):
            pref = self._lido_attr(app, "pref")
            val  = self._text(app)
            if not val:
                continue
            if pref == "preferred" or (
                not p.preferred and pref != "alternate"
            ):
                p.preferred = val
            else:
                p.alternate.append(val)
        gml = self._find("lido:gml", place_el)
        p.geo = _extract_gml_pos(gml if gml is not None else place_el)
        return p

    # -- parse sections ------------------------------------------------------

    def _parse_ids(self):
        r     = self.record
        id_el = self._find("lido:lidoRecID")
        if id_el is None:
            self._warn("Missing lido:lidoRecID")
        else:
            r.rec_id = self._text(id_el)
        for el in self._findall("lido:objectPublishedID"):
            v = self._text(el)
            if v:
                r.published_ids.append(v)
        if not r.published_ids:
            self._warn("No lido:objectPublishedID found")

    def _parse_category(self):
        r   = self.record
        cat = self._find("lido:category")
        if cat is None:
            self._warn("Missing lido:category")
            return
        r.category_uri = self._first_text("lido:conceptID", cat)
        r.category     = self._first_text("lido:term", cat)

    def _parse_classification(self):
        r  = self.record
        dm = self._find("lido:descriptiveMetadata")
        if dm is None:
            self._warn("Missing lido:descriptiveMetadata")
            return
        r.language = dm.get(_XML_LANG) or "de"

        wt_els = self._findall(
            "lido:descriptiveMetadata/lido:objectClassificationWrap/"
            "lido:objectWorkTypeWrap/lido:objectWorkType"
        )
        if not wt_els:
            self._warn("Missing lido:objectWorkType")
        for wt in wt_els:
            t = self._first_text("lido:term", wt)
            if t:
                r.object_type     = t
                r.object_type_uri = self._first_text("lido:conceptID", wt)
                break

        for cl in self._findall(
            "lido:descriptiveMetadata/lido:objectClassificationWrap/"
            "lido:classificationWrap/lido:classification"
        ):
            cl_type = self._lido_attr(cl, "type")
            for term_el in self._findall("lido:term", cl):
                t = self._text(term_el)
                if t:
                    uri = self._first_text("lido:conceptID", cl)
                    r.classifications.append((cl_type, t, uri))

    def _parse_identification(self):
        r = self.record

        title_sets = self._findall(
            "lido:descriptiveMetadata/lido:objectIdentificationWrap/"
            "lido:titleWrap/lido:titleSet"
        )
        if not title_sets:
            self._warn("Missing lido:titleSet")
        for ts in title_sets:
            so  = int(self._lido_attr(ts, "sortorder") or "0")
            val = self._first_text("lido:appellationValue", ts)
            if val:
                r.titles.append((so, val))
        if r.titles:
            r.title = min(r.titles, key=lambda x: x[0])[1]

        for ins in self._findall(
            "lido:descriptiveMetadata/lido:objectIdentificationWrap/"
            "lido:inscriptionsWrap/lido:inscriptions"
        ):
            ins_type = self._lido_attr(ins, "type")
            tr = self._first_text("lido:inscriptionTranscription", ins)
            de = self._first_text(
                "lido:inscriptionDescription/lido:descriptiveNoteValue", ins
            )
            if tr or de:
                r.inscriptions.append((ins_type, tr, de))

        rs = self._find(
            "lido:descriptiveMetadata/lido:objectIdentificationWrap/"
            "lido:repositoryWrap/lido:repositorySet"
        )
        if rs is None:
            self._warn("Missing lido:repositorySet")
        else:
            r.repository_name = self._first_text(
                "lido:repositoryName/lido:legalBodyName/lido:appellationValue",
                rs,
            )
            r.repository_uri = self._first_text(
                "lido:repositoryName/lido:legalBodyID", rs
            )
            r.repository_url = self._first_text(
                "lido:repositoryName/lido:legalBodyWeblink", rs
            )
            wid_el = self._find("lido:workID", rs)
            if wid_el is not None:
                r.work_id      = self._text(wid_el)
                r.work_id_type = self._lido_attr(wid_el, "type")
            else:
                self._warn("Missing lido:workID")

            loc = self._find("lido:repositoryLocation", rs)
            if loc is not None:
                r.repository_loc = self._first_text(
                    "lido:namePlaceSet/lido:appellationValue", loc
                )
                r.geo_point = _extract_gml_pos(loc)
                pop = self._find("lido:partOfPlace", loc)
                if pop is not None:
                    r.city     = self._first_text(
                        "lido:namePlaceSet/lido:appellationValue", pop
                    )
                    r.city_uri = self._first_text("lido:placeID", pop)

        for ds in self._findall(
            "lido:descriptiveMetadata/lido:objectIdentificationWrap/"
            "lido:objectDescriptionWrap/lido:objectDescriptionSet"
        ):
            v = self._first_text("lido:descriptiveNoteValue", ds)
            s = self._first_text("lido:sourceDescriptiveNote", ds)
            if v:
                r.descriptions.append((self._lido_attr(ds, "type"), v, s))

        for ms in self._findall(
            "lido:descriptiveMetadata/lido:objectIdentificationWrap/"
            "lido:objectMeasurementsWrap/lido:objectMeasurementsSet"
        ):
            m = Measurement()
            m.display = self._first_text("lido:displayObjectMeasurements", ms)
            mset = self._find(
                "lido:objectMeasurements/lido:measurementsSet", ms
            )
            if mset is not None:
                for mt in self._findall("lido:measurementType", mset):
                    v = self._text(mt)
                    if mt.get(_XML_LANG) == "en":
                        m.type_en = v
                    elif not m.type_de:
                        m.type_de = v
                m.unit  = self._first_text("lido:measurementUnit", mset)
                m.value = self._first_text("lido:measurementValue", mset)
            r.measurements.append(m)

    def _parse_events(self):
        ev_sets = self._findall(
            "lido:descriptiveMetadata/lido:eventWrap/lido:eventSet"
        )
        if not ev_sets:
            self._warn("No lido:eventSet found")

        for es in ev_sets:
            ev_el = self._find("lido:event", es)
            if ev_el is None:
                self._warn("lido:eventSet has no lido:event child")
                continue
            ev = Event()

            et_el = self._find("lido:eventType", ev_el)
            if et_el is None:
                self._warn("lido:event missing lido:eventType")
            else:
                ev.event_type_uri = self._first_text("lido:conceptID", et_el)
                for t in self._findall("lido:term", et_el):
                    if t.get(_XML_LANG) == "en":
                        ev.event_type = self._text(t)
                        break
                if not ev.event_type:
                    ev.event_type = self._first_text("lido:term", et_el)

            date_el = self._find("lido:eventDate", ev_el)
            if date_el is not None:
                ev.display_date = self._first_text(
                    "lido:displayDate", date_el
                )
                earliest_el = self._find(
                    "lido:date/lido:earliestDate", date_el
                )
                if earliest_el is not None:
                    ev.earliest       = self._text(earliest_el)
                    ev.date_estimated = (
                        self._lido_attr(earliest_el, "type") == "estimated"
                    )
                ev.latest = self._first_text(
                    "lido:date/lido:latestDate", date_el
                )

            ep_el = self._find("lido:eventPlace", ev_el)
            if ep_el is not None:
                disp_el     = self._find("lido:displayPlace", ep_el)
                place_inner = self._find("lido:place", ep_el)
                if place_inner is not None:
                    ev.place = self._place_ref(place_inner)
                else:
                    ev.place = PlaceRef()
                if disp_el is not None and self._text(disp_el):
                    ev.place.display = self._text(disp_el)
                elif ev.place.preferred:
                    ev.place.display = ev.place.preferred

            for ea in self._findall("lido:eventActor", ev_el):
                display  = self._first_text("lido:displayActorInRole", ea)
                air_list = self._findall("lido:actorInRole", ea)
                if not air_list and not display:
                    self._warn(
                        f"lido:eventActor in '{ev.event_type}' has no "
                        f"actorInRole and no displayActorInRole"
                    )
                for air in air_list:
                    a        = EventActor(display=display)
                    actor_el = self._find("lido:actor", air)
                    if actor_el is not None:
                        a.actor_type = self._lido_attr(actor_el, "type")
                        a.actor_id   = self._first_text(
                            "lido:actorID", actor_el
                        )
                        a.name = self._first_text(
                            "lido:nameActorSet/lido:appellationValue",
                            actor_el,
                        )
                    role_el = self._find("lido:roleActor", air)
                    if role_el is not None:
                        a.role     = self._first_text("lido:term", role_el)
                        a.role_uri = self._first_text(
                            "lido:conceptID", role_el
                        )
                    ev.actors.append(a)
                if not air_list and display:
                    ev.actors.append(EventActor(display=display))

            for emt in self._findall("lido:eventMaterialsTech", ev_el):
                dmt      = self._first_text("lido:displayMaterialsTech", emt)
                tmt_list = self._findall(
                    "lido:materialsTech/lido:termMaterialsTech", emt
                )
                for tmt in tmt_list:
                    mt_type = self._lido_attr(tmt, "type")
                    for term_el in self._findall("lido:term", tmt):
                        # all terms included — no addedSearchTerm suppression
                        ref = ConceptRef(
                            term=self._text(term_el),
                            language=term_el.get(_XML_LANG) or "",
                        )
                        cid = self._find("lido:conceptID", tmt)
                        if cid is not None:
                            ref.uri = self._text(cid)
                        if "technique" in mt_type.lower():
                            ev.techniques.append(ref)
                        else:
                            ev.materials.append(ref)
                if not tmt_list and dmt:
                    ev.materials.append(ConceptRef(term=dmt))

            for eds in self._findall("lido:eventDescriptionSet", ev_el):
                v = self._first_text("lido:descriptiveNoteValue", eds)
                if v:
                    ev.descriptions.append(v)

            self.record.events.append(ev)

    def _parse_related_works(self):
        for rws in self._findall(
            "lido:descriptiveMetadata/lido:objectRelationWrap/"
            "lido:relatedWorksWrap/lido:relatedWorkSet"
        ):
            rw = RelatedWork()
            rw.display = self._first_text(
                "lido:relatedWork/lido:displayObject", rws
            )
            rw.url = self._first_text(
                "lido:relatedWork/lido:object/lido:objectWebResource", rws
            )
            obj_id_el = self._find(
                "lido:relatedWork/lido:object/lido:objectID", rws
            )
            if obj_id_el is not None:
                rw.object_id        = self._text(obj_id_el)
                rw.object_id_source = self._lido_attr(obj_id_el, "source")
            for note in self._findall(
                "lido:relatedWork/lido:object/lido:objectNote", rws
            ):
                note_type = self._lido_attr(note, "type")
                val       = self._text(note)
                if note_type == "description" and val:
                    rw.description_note = val
                elif note_type == "title" and val:
                    rw.title_note = val
            rw.relation_type = self._first_text(
                "lido:relatedWorkRelType/lido:term", rws
            )
            if rw.display and rw.display not in ("[]",):
                self.record.related_works.append(rw)

    def _parse_admin(self):
        r   = self.record
        adm = self._find("lido:administrativeMetadata")
        if adm is None:
            self._warn("Missing lido:administrativeMetadata")
            return

        r.record_source = self._first_text(
            "lido:recordWrap/lido:recordSource/"
            "lido:legalBodyName/lido:appellationValue",
            adm,
        )
        r.record_source_url = self._first_text(
            "lido:recordWrap/lido:recordSource/lido:legalBodyWeblink", adm
        )
        r.record_type = self._first_text(
            "lido:recordWrap/lido:recordType/lido:term", adm
        )

        for rr in self._findall("lido:recordWrap/lido:recordRights", adm):
            rt_el = self._find("lido:rightsType", rr)
            if rt_el is not None:
                cid = self._find("lido:conceptID", rt_el)
                if cid is not None:
                    r.license_uri = self._text(cid)
                    r.license     = self._first_text("lido:term", rt_el)
            holder_el = self._find("lido:rightsHolder", rr)
            if holder_el is not None and not r.rights_holder:
                r.rights_holder = self._first_text(
                    "lido:legalBodyName/lido:appellationValue", holder_el
                )
                r.rights_holder_uri = self._first_text(
                    "lido:legalBodyID", holder_el
                )

        for ri in self._findall("lido:recordWrap/lido:recordInfoSet", adm):
            kind = _recinfo_kind(self._lido_attr(ri, "type"))
            link = self._first_text("lido:recordInfoLink", ri)
            for md in self._findall("lido:recordMetadataDate", ri):
                md_type = self._lido_attr(md, "type")
                val     = self._text(md)
                if kind == "original":
                    if "created"  in md_type and not r.created:
                        r.created = val
                    if "modified" in md_type:
                        r.modified = val
                    if link and not r.record_info_link:
                        r.record_info_link = link
                elif kind == "harvest":
                    if "created" in md_type and not r.harvested:
                        r.harvested = val
                    if link and not r.harvest_link:
                        r.harvest_link = link
                else:
                    if "created"  in md_type and not r.created:
                        r.created = val
                    if "modified" in md_type:
                        r.modified = val
                    if link and not r.record_info_link:
                        r.record_info_link = link

        for rs in self._findall("lido:resourceWrap/lido:resourceSet", adm):
            res = Resource()
            res_id_el = self._find("lido:resourceID", rs)
            if res_id_el is not None:
                res.resource_id = self._text(res_id_el)
                res.source      = self._lido_attr(res_id_el, "source")
            so = self._lido_attr(rs, "sortorder")
            res.sort_order = int(so) if so.isdigit() else 0

            for rep in self._findall("lido:resourceRepresentation", rs):
                kind = _repr_kind(self._lido_attr(rep, "type"))
                url  = self._first_text("lido:linkResource", rep)
                if kind == "provided":
                    res.full_url = url
                    for mset in self._findall(
                        "lido:resourceMeasurementsSet", rep
                    ):
                        mt = self._first_text("lido:measurementType", mset)
                        mv = self._first_text("lido:measurementValue", mset)
                        if "width"  in mt.lower(): res.width  = mv
                        if "height" in mt.lower(): res.height = mv
                elif kind == "preview":
                    res.preview_url = url
                elif url and not res.full_url:
                    res.full_url = url

            res_type_el = self._find("lido:resourceType/lido:term", rs)
            if res_type_el is not None:
                res.resource_type = self._text(res_type_el)

            persp_el = self._find("lido:resourcePerspective", rs)
            if persp_el is not None:
                res.perspective_uri = self._first_text(
                    "lido:conceptID", persp_el
                )
                for t in self._findall("lido:term", persp_el):
                    res.perspective = self._text(t)
                    break

            res.date_taken = self._first_text(
                "lido:resourceDateTaken/lido:displayDate", rs
            )

            for rr in self._findall("lido:rightsResource", rs):
                rt_el = self._find("lido:rightsType", rr)
                if rt_el is not None:
                    cid = self._find("lido:conceptID", rt_el)
                    if cid is not None:
                        res.license_uri = self._text(cid)
                        res.license     = self._first_text(
                            "lido:term", rt_el
                        )
                if not res.rights_holder:
                    res.rights_holder = self._first_text(
                        "lido:rightsHolder/lido:legalBodyName/"
                        "lido:appellationValue",
                        rr,
                    )

            if res.full_url or res.preview_url:
                r.resources.append(res)

        r.resources.sort(key=lambda x: x.sort_order)

    def parse(self) -> LidoRecord:
        self._parse_ids()
        self._parse_category()
        self._parse_classification()
        self._parse_identification()
        self._parse_events()
        self._parse_related_works()
        self._parse_admin()
        return self.record


# ---------------------------------------------------------------------------
# HTML Renderer
# ---------------------------------------------------------------------------
class HtmlRenderer:
    """
    Renders LidoRecord objects to clean semantic HTML optimised for
    vector database ingestion.

    All parsed LIDO content is rendered — nothing is omitted from the
    HTML body.
    """

    def render_page(self, rec: LidoRecord) -> str:
        return (
            f'<!DOCTYPE html>\n'
            f'<html lang="{escape(rec.language)}">\n'
            f'{self._head(rec.title or rec.rec_id, [rec])}\n'
            f'<body>\n'
            f'{self._article(rec)}\n'
            f'</body>\n'
            f'</html>'
        )

    def render_article(self, rec: LidoRecord) -> str:
        return self._article(rec)

    # ------------------------------------------------------------------ #
    #  Head                                                               #
    # ------------------------------------------------------------------ #

    def _head(self, title: str, records: list[LidoRecord]) -> str:
        meta_lines: list[str] = []
        for rec in records:
            meta_lines.extend(self._meta_tags(rec))
        canonical = ""
        if records and records[0].published_ids:
            canonical = (
                f'  <link rel="canonical" '
                f'href="{escape(records[0].published_ids[0])}">\n'
            )
        return (
            f'<head>\n'
            f'  <meta charset="UTF-8">\n'
            f'  <meta name="generator" content="lido2html.py">\n'
            f'{canonical}'
            f'{"".join(meta_lines)}'
            f'  <title>{escape(title)}</title>\n'
            f'  <style>{_CSS}</style>\n'
            f'</head>'
        )

    @staticmethod
    def _meta_tags(rec: LidoRecord) -> list[str]:
        lines: list[str] = []

        def m(name: str, val: str):
            if val:
                lines.append(
                    f'  <meta name="{escape(name)}" '
                    f'content="{escape(val)}">\n'
                )

        m("lido:id",            rec.rec_id)
        m("lido:workID",        rec.work_id)
        m("lido:objectType",    rec.object_type)
        m("lido:objectTypeURI", rec.object_type_uri)
        m("lido:repository",    rec.repository_name)
        m("lido:repositoryURI", rec.repository_uri)
        m("lido:city",          rec.city)
        m("lido:cityURI",       rec.city_uri)
        m("lido:created",       rec.created)
        m("lido:modified",      rec.modified)
        m("lido:harvested",     rec.harvested)
        m("lido:license",       rec.license)
        m("lido:licenseURI",    rec.license_uri)
        if rec.geo_point:
            m("lido:geo", rec.geo_point)
        for ev in rec.events:
            for mat in ev.materials:
                if mat.term: m("lido:material",    mat.term)
                if mat.uri:  m("lido:materialURI", mat.uri)
            for tec in ev.techniques:
                if tec.term: m("lido:technique", tec.term)
            if ev.place.geo: m("lido:eventGeo", ev.place.geo)
            if ev.place.uri: m("lido:placeURI", ev.place.uri)

        return lines

    # ------------------------------------------------------------------ #
    #  Article                                                            #
    # ------------------------------------------------------------------ #

    def _article(self, rec: LidoRecord) -> str:
        parts: list[str] = []

        # parse warnings
        if rec.parse_warnings:
            warns = "".join(
                f'<li>{escape(w)}</li>' for w in rec.parse_warnings
            )
            parts.append(
                f'<details><summary class="warn">'
                f'⚠ {len(rec.parse_warnings)} parse warning(s)</summary>'
                f'<ul>{warns}</ul></details>'
            )

        # title
        if rec.title:
            parts.append(
                f'<h1 itemprop="name">{escape(rec.title)}</h1>'
            )

        # all published URLs
        if rec.published_ids:
            url_links = " ".join(
                f'<a href="{escape(u)}" itemprop="url">{escape(u)}</a>'
                for u in rec.published_ids
            )
            parts.append(f'<p data-field="published-ids">{url_links}</p>')

        # category
        if rec.category:
            parts.append(
                f'<p data-section="category" '
                f'data-uri="{escape(rec.category_uri)}">'
                f'{escape(rec.category)}</p>'
            )

        # classification tags
        cl_terms: list[str] = []
        if rec.object_type:
            cl_terms.append(
                f'<span class="tag" '
                f'data-uri="{escape(rec.object_type_uri)}">'
                f'{escape(rec.object_type)}</span>'
            )
        for cl_type, cl_term, cl_uri in rec.classifications:
            cl_terms.append(
                f'<span class="tag" '
                f'data-classification-type="{escape(cl_type)}" '
                f'data-uri="{escape(cl_uri)}">'
                f'{escape(cl_term)}</span>'
            )
        if cl_terms:
            parts.append(
                f'<p data-section="classification">'
                f'{"".join(cl_terms)}</p>'
            )

        # repository / location
        repo_parts = list(filter(None, [
            (
                f'<a href="{escape(rec.repository_url)}">'
                f'{escape(rec.repository_name)}</a>'
                if rec.repository_url
                else escape(rec.repository_name)
            ) if rec.repository_name else "",
            escape(rec.city) if rec.city else "",
            (
                f'Inventory: '
                f'<span data-field="work-id">{escape(rec.work_id)}</span>'
            ) if rec.work_id else "",
        ]))
        if repo_parts:
            parts.append(
                f'<p data-section="repository">'
                f'{". ".join(repo_parts)}.</p>'
            )

        # measurements
        if rec.measurements:
            meas = [
                m.display or f"{m.value} {m.unit}".strip()
                for m in rec.measurements
                if m.display or m.value
            ]
            if meas:
                parts.append(
                    f'<p data-section="measurements">'
                    f'Measurements: {escape("; ".join(meas))}.</p>'
                )

        # inscriptions
        if rec.inscriptions:
            parts.append('<section data-section="inscriptions">')
            parts.append('<h2>Inscriptions</h2>')
            for ins_type, trans, desc in rec.inscriptions:
                if desc:
                    parts.append(
                        f'<p data-inscription-type="{escape(ins_type)}">'
                        f'{escape(desc)}</p>'
                    )
                if trans:
                    parts.append(
                        f'<p data-inscription-type="{escape(ins_type)}">'
                        f'Inscription: {escape(trans)}</p>'
                    )
            parts.append('</section>')

        # descriptions
        if rec.descriptions:
            parts.append(
                '<section data-section="description" '
                'itemprop="description">'
            )
            parts.append('<h2>Description</h2>')
            for dtype, text, src in rec.descriptions:
                if text:
                    parts.append(
                        f'<p data-description-type="{escape(dtype)}">'
                        f'{escape(text)}</p>'
                    )
                if src:
                    parts.append(
                        f'<p class="source-note">'
                        f'Source: {escape(src)}</p>'
                    )
            parts.append('</section>')

        # events
        if rec.events:
            parts.append('<section data-section="events">')
            parts.append('<h2>Events</h2>')
            for ev in rec.events:
                prose = self._event_prose(ev)
                if prose:
                    parts.append(
                        f'<div class="event-block" '
                        f'data-event-type="{escape(ev.event_type)}" '
                        f'data-event-type-uri='
                        f'"{escape(ev.event_type_uri)}">'
                        f'<p>{prose}</p>'
                        f'</div>'
                    )
            parts.append('</section>')

        # rights and license
        rights_parts: list[str] = []
        if rec.rights_holder:
            rights_parts.append(
                f'<span data-field="rights-holder" '
                f'data-uri="{escape(rec.rights_holder_uri)}">'
                f'{escape(rec.rights_holder)}</span>'
            )
        if rec.license:
            if rec.license_uri:
                rights_parts.append(
                    f'<a href="{escape(rec.license_uri)}">'
                    f'{escape(rec.license)}</a>'
                )
            else:
                rights_parts.append(escape(rec.license))
        if rights_parts:
            parts.append(
                f'<p data-section="rights">'
                f'{". ".join(rights_parts)}.</p>'
            )

        # related works — all entries including collection descriptions
        if rec.related_works:
            parts.append('<section data-section="related-works">')
            parts.append('<h2>Related Works</h2>')
            parts.append('<ul>')
            for rw in rec.related_works:
                display = (
                    rw.description_note
                    or rw.title_note
                    or rw.display
                ).strip()
                if not display:
                    continue
                rel = (
                    f' <span data-relation-type='
                    f'"{escape(rw.relation_type)}">'
                    f'({escape(rw.relation_type)})</span>'
                    if rw.relation_type else ""
                )
                if rw.url:
                    parts.append(
                        f'<li><a href="{escape(rw.url)}">'
                        f'{escape(display)}</a>{rel}</li>'
                    )
                else:
                    parts.append(
                        f'<li>{escape(display)}{rel}</li>'
                    )
            parts.append('</ul>')
            parts.append('</section>')

        # images
        if rec.resources:
            parts.append(
                '<section data-section="images" aria-label="images">'
            )
            parts.append('<h2>Images</h2>')
            parts.append('<div class="images">')
            for res in rec.resources:
                full    = res.full_url or res.preview_url
                preview = res.preview_url or res.full_url
                persp   = res.perspective or ""
                dim     = (
                    f"{res.width}×{res.height}px"
                    if res.width and res.height else ""
                )
                cap = " | ".join(
                    filter(
                        None,
                        [persp, res.resource_type, res.date_taken, dim],
                    )
                )
                img_rights = " ".join(
                    filter(None, [res.rights_holder, res.license])
                )
                parts.append(
                    f'<figure\n'
                    f'  data-perspective="{escape(persp)}"\n'
                    f'  data-perspective-uri='
                    f'"{escape(res.perspective_uri)}"\n'
                    f'  data-full-url="{escape(full)}"\n'
                    f'  data-source="{escape(res.source)}">\n'
                    f'  <a href="{escape(full)}" target="_blank">\n'
                    f'    <img src="{escape(preview)}"\n'
                    f'         alt="{escape(rec.title)} {escape(persp)}"\n'
                    f'         loading="lazy">\n'
                    f'  </a>\n'
                    f'  <figcaption>{escape(cap)}'
                    + (
                        f'<br><small>{escape(img_rights)}</small>'
                        if img_rights else ""
                    )
                    + f'</figcaption>\n'
                    f'</figure>'
                )
            parts.append('</div>')
            parts.append('</section>')

        inner = "\n".join(parts)
        return (
            f'<article\n'
            f'  id="{escape(_safe_id(rec.rec_id))}"\n'
            f'  data-record-id="{escape(rec.rec_id)}"\n'
            f'  data-object-type="{escape(rec.object_type)}"\n'
            f'  data-repository="{escape(rec.repository_name)}"\n'
            f'  itemscope itemtype="https://schema.org/CreativeWork">\n'
            f'{inner}\n'
            f'</article>'
        )

    # ------------------------------------------------------------------ #
    #  Event prose                                                        #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _event_prose(ev: Event) -> str:
        frags: list[str] = []
        if ev.event_type:
            frags.append(escape(ev.event_type))
        if ev.display_date:
            date_str = ev.display_date
            if ev.date_estimated:
                date_str += " (estimated)"
            frags.append(escape(date_str))
        if ev.place.display:
            place_str = ev.place.display
            if ev.place.alternate:
                place_str += f" ({', '.join(ev.place.alternate)})"
            geo_attr = (
                f' data-geo="{escape(ev.place.geo)}"'
                if ev.place.geo else ""
            )
            uri_attr = (
                f' data-place-uri="{escape(ev.place.uri)}"'
                if ev.place.uri else ""
            )
            frags.append(
                f'in <span{geo_attr}{uri_attr}>'
                f'{escape(place_str)}</span>'
            )
        actors: list[str] = []
        for a in ev.actors:
            name = a.display or a.name
            if name:
                role_str = f" ({escape(a.role)})" if a.role else ""
                if a.actor_id:
                    actors.append(
                        f'<a href="{escape(a.actor_id)}">'
                        f'{escape(name)}</a>{role_str}'
                    )
                else:
                    actors.append(f'{escape(name)}{role_str}')
        if actors:
            frags.append("by " + ", ".join(actors))
        if ev.materials:
            mats = ", ".join(
                f'<span data-uri="{escape(m.uri)}">{escape(m.term)}</span>'
                if m.uri else escape(m.term)
                for m in ev.materials if m.term
            )
            if mats:
                frags.append(f"material: {mats}")
        if ev.techniques:
            techs = ", ".join(
                escape(t.term) for t in ev.techniques if t.term
            )
            if techs:
                frags.append(f"technique: {techs}")
        for desc in ev.descriptions:
            frags.append(escape(desc))
        return ". ".join(frags)


# ---------------------------------------------------------------------------
# Combined HTML page builder
# ---------------------------------------------------------------------------
def _safe_id(text: str) -> str:
    return re.sub(r"[^\w\-]", "_", text or "unknown")


def build_combined_html(
    records: list[LidoRecord],
    title: str = "LIDO Records",
) -> str:
    """
    Render a list of LidoRecord objects into one self-contained HTML file.
    One <article> per record, shared <style> in <head>.
    """
    renderer = HtmlRenderer()
    articles = "\n\n".join(renderer.render_article(rec) for rec in records)
    all_meta: list[str] = []
    for rec in records:
        all_meta.extend(HtmlRenderer._meta_tags(rec))
    return (
        f'<!DOCTYPE html>\n'
        f'<html lang="de">\n'
        f'<head>\n'
        f'  <meta charset="UTF-8">\n'
        f'  <meta name="generator" content="lido2html.py">\n'
        f'  <meta name="lido:recordCount" content="{len(records)}">\n'
        f'{"".join(all_meta)}'
        f'  <title>{escape(title)}</title>\n'
        f'  <style>{_CSS}</style>\n'
        f'</head>\n'
        f'<body>\n'
        f'{articles}\n'
        f'</body>\n'
        f'</html>'
    )


# ---------------------------------------------------------------------------
# Chunked file writer
# ---------------------------------------------------------------------------
def _write_chunked_html(
    records: list[LidoRecord],
    output_file: Path,
    title: str = "LIDO Records",
    chunk_size_mb: float = 256.0,
) -> list[Path]:
    """
    Write one or more HTML files from *records*.

    If all records fit within *chunk_size_mb* megabytes a single file is
    written at *output_file* with no numeric suffix.

    If the content exceeds the limit records are split into chunks written as:
        output_file.stem + "1" + output_file.suffix   (first chunk)
        output_file.stem + "2" + output_file.suffix
        …

    Each chunk is a fully self-contained HTML document.
    Split points are always on record boundaries.

    The size estimate per record includes both the <article> body and the
    <meta> tags that build_combined_html writes into <head> for that record,
    matching the actual output size.

    Returns:
        List of Path objects that were actually written.
    """
    limit_bytes = int(chunk_size_mb * 1024 * 1024)

    # fast path: try everything in one file first
    html    = build_combined_html(records, title=title)
    encoded = html.encode("utf-8")
    if len(encoded) <= limit_bytes:
        output_file.write_bytes(encoded)
        log.info(
            "Written: %s  (%d records, %.1f MB)",
            output_file, len(records), len(encoded) / 1024 / 1024,
        )
        return [output_file]

    # chunking needed
    log.info(
        "Output would be %.1f MB — splitting into ≤%.0f MB chunks",
        len(encoded) / 1024 / 1024,
        chunk_size_mb,
    )

    stem    = output_file.stem
    suffix  = output_file.suffix
    parent  = output_file.parent
    written: list[Path] = []

    # Fixed envelope cost: DOCTYPE + html + head shell + style + body tags,
    # measured with zero records so it is stable across chunks.
    _envelope_bytes = len(
        build_combined_html([], title=title).encode("utf-8")
    )
    log.debug("Envelope size: %d bytes", _envelope_bytes)

    renderer = HtmlRenderer()

    def _record_bytes(rec: LidoRecord) -> int:
        """
        Byte cost of one record as it appears in build_combined_html:
          - <article> body
          - <meta> tags written into <head>
          - two-newline separator between articles
        """
        article   = renderer.render_article(rec).encode("utf-8")
        meta      = "".join(HtmlRenderer._meta_tags(rec)).encode("utf-8")
        separator = b"\n\n"
        return len(article) + len(meta) + len(separator)

    chunk_idx      = 1
    chunk_records: list[LidoRecord] = []
    pending_bytes  = _envelope_bytes

    for rec in records:
        rec_bytes = _record_bytes(rec)

        # warn if a single record exceeds the limit on its own
        if (
            _envelope_bytes + rec_bytes > limit_bytes
            and not chunk_records
        ):
            log.warning(
                "Record '%s' alone is %.1f MB which exceeds the chunk "
                "limit of %.0f MB — writing it to its own file",
                rec.rec_id,
                (_envelope_bytes + rec_bytes) / 1024 / 1024,
                chunk_size_mb,
            )

        # flush current chunk before it would exceed the limit
        if chunk_records and pending_bytes + rec_bytes > limit_bytes:
            path          = parent / f"{stem}{chunk_idx}{suffix}"
            chunk_html    = build_combined_html(
                chunk_records,
                title=f"{title} ({chunk_idx})",
            )
            chunk_encoded = chunk_html.encode("utf-8")
            path.write_bytes(chunk_encoded)
            actual_mb = len(chunk_encoded) / 1024 / 1024
            log.info(
                "  Chunk %d → %s  (%d records, %.1f MB)",
                chunk_idx, path.name, len(chunk_records), actual_mb,
            )
            if actual_mb > chunk_size_mb:
                log.warning(
                    "  Chunk %d is %.1f MB (exceeds %.0f MB limit) — "
                    "consider reducing --chunk-size",
                    chunk_idx, actual_mb, chunk_size_mb,
                )
            written.append(path)
            chunk_idx     += 1
            chunk_records  = []
            pending_bytes  = _envelope_bytes

        chunk_records.append(rec)
        pending_bytes += rec_bytes

    # flush final chunk
    if chunk_records:
        path          = parent / f"{stem}{chunk_idx}{suffix}"
        chunk_html    = build_combined_html(
            chunk_records,
            title=f"{title} ({chunk_idx})",
        )
        chunk_encoded = chunk_html.encode("utf-8")
        path.write_bytes(chunk_encoded)
        actual_mb = len(chunk_encoded) / 1024 / 1024
        log.info(
            "  Chunk %d → %s  (%d records, %.1f MB)",
            chunk_idx, path.name, len(chunk_records), actual_mb,
        )
        if actual_mb > chunk_size_mb:
            log.warning(
                "  Chunk %d is %.1f MB (exceeds %.0f MB limit) — "
                "consider reducing --chunk-size",
                chunk_idx, actual_mb, chunk_size_mb,
            )
        written.append(path)

    log.info(
        "Wrote %d chunk file(s) for '%s'", len(written), output_file.name
    )
    return written


# ---------------------------------------------------------------------------
# XML parsing helpers
# ---------------------------------------------------------------------------
def split_lido_records(raw_text: str) -> list[str]:
    chunks = re.split(r"\n\s*---\s*\n", raw_text.strip())
    results: list[str] = []
    for chunk in chunks:
        chunk = chunk.strip()
        if not chunk:
            continue
        if "<OAI-PMH" in chunk or "<oai:OAI-PMH" in chunk:
            inner = re.findall(
                r"(<lido:lido\b.*?</lido:lido>)", chunk, re.DOTALL
            )
            results.extend(inner)
        else:
            results.append(chunk)
    return results


def parse_lido_element(xml_string: str) -> ET.Element:
    if "xmlns:lido=" not in xml_string[:500]:
        xml_string = xml_string.replace(
            "<lido:lido",
            '<lido:lido xmlns:lido="http://www.lido-schema.org" '
            'xmlns:gml="http://www.opengis.net/gml"',
            1,
        )
    try:
        return ET.fromstring(xml_string)
    except ET.ParseError as e:
        raise ValueError(f"XML parse error: {e}") from e


def parse_records_from_text(
    text: str,
    source_file: str = "",
) -> tuple[list[LidoRecord], int]:
    records: list[LidoRecord] = []
    errors = 0
    for xml_str in split_lido_records(text):
        try:
            rec = LidoParser(parse_lido_element(xml_str)).parse()
            rec.source_file = source_file
            if rec.parse_warnings:
                log.warning(
                    "%s: %d parse warning(s) — run with -v to see details",
                    rec.rec_id or source_file,
                    len(rec.parse_warnings),
                )
            records.append(rec)
        except Exception as exc:
            log.error(
                "Parse error in %s: %s", source_file or "input", exc
            )
            errors += 1
    return records, errors


# ---------------------------------------------------------------------------
# Path helpers
# ---------------------------------------------------------------------------
def _safe_filename(rec_id: str) -> str:
    return re.sub(r"[^\w\-]", "_", rec_id or "unknown")


def find_lido_files(
    input_dir: Path, pattern: str = "*lido.xml"
) -> list[Path]:
    suffix = pattern.lstrip("*").lower()
    return sorted(
        p for p in input_dir.rglob("*.xml")
        if p.name.lower().endswith(suffix)
    )


def _mirror_output_path(
    input_file: Path, input_root: Path, output_root: Path
) -> Path:
    try:
        rel = input_file.parent.relative_to(input_root)
    except ValueError:
        rel = Path()
    return output_root / rel


# ---------------------------------------------------------------------------
# Stats helpers
# ---------------------------------------------------------------------------
def _empty_stats(files_found: int = 0) -> dict:
    return {
        "files_found":   files_found,
        "files_ok":      0,
        "files_error":   0,
        "records_ok":    0,
        "records_error": 0,
    }


def _accum(stats: dict, ok: int, err: int):
    stats["records_ok"]    += ok
    stats["records_error"] += err
    stats["files_ok"]      += (1 if err == 0 else 0)
    stats["files_error"]   += (1 if err  > 0 else 0)


# ---------------------------------------------------------------------------
# Conversion entry points
# ---------------------------------------------------------------------------
def convert_file_to_files(
    input_path: Path,
    output_dir: Path,
    single_file: bool = False,
    chunk_size_mb: float = 256.0,
) -> tuple[int, int]:
    """Single XML → one HTML per record, or one combined HTML file."""
    output_dir.mkdir(parents=True, exist_ok=True)
    records, err = parse_records_from_text(
        input_path.read_text(encoding="utf-8"),
        source_file=input_path.name,
    )
    if not records:
        return 0, err

    renderer = HtmlRenderer()
    if single_file:
        out = output_dir / f"{input_path.stem}.html"
        _write_chunked_html(
            records,
            out,
            title=input_path.stem,
            chunk_size_mb=chunk_size_mb,
        )
    else:
        for rec in records:
            out = output_dir / f"{_safe_filename(rec.rec_id)}.html"
            out.write_text(renderer.render_page(rec), encoding="utf-8")
            log.info(
                "  ✓ %-60s [%s]",
                (rec.title or rec.rec_id)[:60],
                rec.object_type or "?",
            )
    return len(records), err


def convert_directory_to_files(
    input_dir: Path,
    output_dir: Path,
    pattern: str = "*lido.xml",
    single_file_per_input: bool = False,
    workers: int = 4,
    chunk_size_mb: float = 256.0,
) -> dict:
    """Directory → mirrored directory of HTML files."""
    lido_files = find_lido_files(input_dir, pattern)
    if not lido_files:
        log.warning(
            "No files matching '%s' found under %s", pattern, input_dir
        )
        return _empty_stats()

    log.info(
        "Found %d LIDO file(s) (pattern: %s)", len(lido_files), pattern
    )
    stats = _empty_stats(files_found=len(lido_files))

    def _one(p: Path) -> tuple[int, int]:
        out_sub = _mirror_output_path(p, input_dir, output_dir)
        out_sub.mkdir(parents=True, exist_ok=True)
        log.info("Processing: %s", p.relative_to(input_dir))
        try:
            return convert_file_to_files(
                p, out_sub, single_file_per_input, chunk_size_mb
            )
        except Exception as exc:
            log.error("Failed %s: %s", p, exc)
            return 0, 1

    if workers > 1:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for f in as_completed(
                {ex.submit(_one, p): p for p in lido_files}
            ):
                _accum(stats, *f.result())
    else:
        for p in lido_files:
            _accum(stats, *_one(p))
    return stats


def convert_directory_to_single_file(
    input_dir: Path,
    output_file: Path,
    pattern: str = "*lido.xml",
    workers: int = 4,
    chunk_size_mb: float = 256.0,
) -> dict:
    """Directory → single combined HTML file (chunked if needed)."""
    lido_files = find_lido_files(input_dir, pattern)
    if not lido_files:
        log.warning(
            "No files matching '%s' found under %s", pattern, input_dir
        )
        return _empty_stats()

    log.info(
        "Found %d file(s) — merging into %s", len(lido_files), output_file
    )
    stats   = _empty_stats(files_found=len(lido_files))
    indexed: dict[int, tuple[list[LidoRecord], int]] = {}

    def _parse(idx_path: tuple[int, Path]):
        idx, p = idx_path
        try:
            raw  = p.read_text(encoding="utf-8")
            rel  = str(p.relative_to(input_dir))
            recs, errs = parse_records_from_text(raw, source_file=rel)
            log.info("  Parsed %-50s → %d record(s)", rel, len(recs))
            return idx, recs, errs
        except Exception as exc:
            log.error("Cannot read/parse %s: %s", p, exc)
            return idx, [], 1

    if workers > 1:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futures = {
                ex.submit(_parse, (i, p)): i
                for i, p in enumerate(lido_files)
            }
            for f in as_completed(futures):
                idx, recs, errs = f.result()
                indexed[idx] = (recs, errs)
    else:
        for i, p in enumerate(lido_files):
            idx, recs, errs = _parse((i, p))
            indexed[idx] = (recs, errs)

    all_records: list[LidoRecord] = []
    for idx in range(len(lido_files)):
        recs, errs = indexed.get(idx, ([], 0))
        all_records.extend(recs)
        _accum(stats, len(recs), errs)

    if not all_records:
        log.error("No records could be parsed from %s", input_dir)
        return stats

    output_file.parent.mkdir(parents=True, exist_ok=True)
    written = _write_chunked_html(
        all_records,
        output_file,
        title=f"LIDO Records — {input_dir.name}",
        chunk_size_mb=chunk_size_mb,
    )
    stats["output_files"]  = [str(p) for p in written]
    stats["total_records"] = len(all_records)
    return stats


# ---------------------------------------------------------------------------
# Backwards-compatible public API
# ---------------------------------------------------------------------------
def convert_lido_to_html(
    input_text: str,
    output_dir: str = ".",
    single_file: bool = False,
    chunk_size_mb: float = 256.0,
) -> list[str]:
    """Convert LIDO XML text to HTML files. Returns list of paths written."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    records, _ = parse_records_from_text(input_text)
    if not records:
        raise ValueError("No LIDO records found in input.")

    renderer = HtmlRenderer()
    written: list[str] = []
    if single_file:
        p     = out / "lido_records.html"
        paths = _write_chunked_html(
            records, p, chunk_size_mb=chunk_size_mb
        )
        written.extend(str(x) for x in paths)
    else:
        for rec in records:
            p = out / f"{_safe_filename(rec.rec_id)}.html"
            p.write_text(renderer.render_page(rec), encoding="utf-8")
            written.append(str(p))
    return written


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description=(
            "Convert LIDO XML to HTML optimised for vector databases.\n\n"
            "MODE A  file → file(s)\n"
            "  python lido2html.py records.xml -o html_output/\n\n"
            "MODE B  directory → directory  (mirrored structure)\n"
            "  python lido2html.py /data/lido/ -o /data/html/\n\n"
            "MODE C  directory → single HTML file\n"
            "  python lido2html.py /data/lido/ -o all_records.html\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument(
        "input",
        help="Input file, directory, or '-' for stdin.",
    )
    p.add_argument(
        "-o", "--output",
        default="html_output",
        metavar="OUTPUT",
        help=(
            "Output path. A path ending in .html triggers single-file "
            "merge mode. (default: html_output)"
        ),
    )
    p.add_argument(
        "--pattern",
        default="*lido.xml",
        help="Glob pattern for directory scan (default: *lido.xml)",
    )
    p.add_argument(
        "--single-file",
        action="store_true",
        help="Merge all records into one HTML output.",
    )
    p.add_argument(
        "--chunk-size",
        type=float,
        default=256.0,
        metavar="MB",
        help=(
            "Maximum size in MB for combined HTML output files. "
            "If exceeded the output is split into numbered files "
            "e.g. out1.html, out2.html … (default: 256)"
        ),
    )
    p.add_argument(
        "--workers",
        type=int,
        default=4,
        help="Parallel threads for directory mode (default: 4)",
    )
    p.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Enable DEBUG logging",
    )
    return p


def _print_summary(stats: dict, inp, out):
    print("\n── Summary ──────────────────────────────────────")
    print(f"  Input          : {inp}")
    print(f"  Output         : {out}")
    if "total_records" in stats:
        print(f"  Total records  : {stats['total_records']}")
    if "output_files" in stats:
        for f in stats["output_files"]:
            print(f"  Output file    : {f}")
    elif "output_file" in stats:
        print(f"  Output file    : {stats['output_file']}")
    if stats.get("files_found"):
        print(f"  Files found    : {stats['files_found']}")
        print(f"  Files OK       : {stats['files_ok']}")
        print(f"  Files w/ error : {stats['files_error']}")
    print(f"  Records OK     : {stats['records_ok']}")
    print(f"  Records error  : {stats['records_error']}")
    print("──────────────────────────────────────────────────")


def main():
    args        = build_parser().parse_args()
    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    output_path = Path(args.output)
    input_path  = Path(args.input) if args.input != "-" else None

    # Mode C — directory → single file
    if (
        input_path
        and input_path.is_dir()
        and output_path.suffix.lower() == ".html"
    ):
        log.info("Mode C: %s → %s", input_path, output_path)
        stats = convert_directory_to_single_file(
            input_dir=input_path,
            output_file=output_path,
            pattern=args.pattern,
            workers=args.workers,
            chunk_size_mb=args.chunk_size,
        )
        _print_summary(stats, input_path, output_path)
        sys.exit(0 if stats["records_error"] == 0 else 1)

    # Mode B — directory → directory
    if input_path and input_path.is_dir():
        log.info("Mode B: %s → %s", input_path, output_path)
        output_path.mkdir(parents=True, exist_ok=True)
        stats = convert_directory_to_files(
            input_dir=input_path,
            output_dir=output_path,
            pattern=args.pattern,
            single_file_per_input=args.single_file,
            workers=args.workers,
            chunk_size_mb=args.chunk_size,
        )
        _print_summary(stats, input_path, output_path)
        sys.exit(0 if stats["files_error"] == 0 else 1)

    # Mode A — single file / stdin
    if args.input == "-":
        raw, source = sys.stdin.read(), "stdin"
    elif input_path and input_path.is_file():
        raw    = input_path.read_text(encoding="utf-8")
        source = str(input_path)
    else:
        log.error("Input '%s' is not a file or directory.", args.input)
        sys.exit(1)

    if output_path.suffix.lower() == ".html":
        out_dir, out_file = output_path.parent, output_path
    else:
        out_dir, out_file = output_path, None

    out_dir.mkdir(parents=True, exist_ok=True)
    records, err = parse_records_from_text(raw, source_file=source)
    if not records:
        log.error("No records found.")
        sys.exit(1)

    renderer = HtmlRenderer()
    if out_file or args.single_file:
        dest = out_file or (out_dir / "lido_records.html")
        _write_chunked_html(
            records,
            dest,
            title=Path(source).stem,
            chunk_size_mb=args.chunk_size,
        )
    else:
        for rec in records:
            dest = out_dir / f"{_safe_filename(rec.rec_id)}.html"
            dest.write_text(renderer.render_page(rec), encoding="utf-8")
            log.info(
                "✓ %-60s [%s]",
                (rec.title or rec.rec_id)[:60],
                rec.object_type or "?",
            )

    _print_summary(
        {"records_ok": len(records), "records_error": err},
        source, out_dir,
    )


if __name__ == "__main__":
    main()
