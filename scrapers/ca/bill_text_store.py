"""OPEN-1496: California's bill text goes from the bulk data dump to the memory store at scrape time.

leginfo.legislature.ca.gov's pages answer the archive HTTP 403, but the text of every bill version is already in the dump
this scraper loads (download.py: BILL_VERSION_TBL.dat, one `bill_xml` file per version). So for each version that has
`bill_xml` the scraper stores it as one object in the memory bucket the collection task already writes to,

    <MEMORY_PREFIX>/ca/_bill_text/<bill_version_id>.xml

and lists a `text/xml` version link next to the billPdf link. The link's address is the dump's own host with the version
id (a truthful source address that nobody fetches); openstates-core's archive (ddp_states/ca.py) recognises it, reads the
object and never asks leginfo. Core's test pins the same layout.
"""
import logging
import os

DUMP_HOST = "downloads.leginfo.legislature.ca.gov"
STORED_TEXT_FOLDER = "ca/_bill_text"
LEGINFO_FACES = "https://leginfo.legislature.ca.gov/faces"

logger = logging.getLogger("openstates.ca-bill-text")
_warned_not_configured = False


def stored_text_address(version_id):
    return "https://{}/pubinfo_load.zip?bill_version_id={}".format(
        DUMP_HOST, version_id
    )


def stored_text_key(prefix, version_id):
    return "{}/{}/{}.xml".format(prefix, STORED_TEXT_FOLDER, version_id)


def _s3_client():
    # Isolated so tests replace this one function; lazy so a run that never stores anything never needs boto3.
    import boto3

    return boto3.client("s3")


def store_bill_xml(version_id, bill_xml):
    """Put one version's XML in the memory store. False (and one warning per run) when MEMORY_BUCKET / MEMORY_PREFIX are
    not set, as in a local run: such a version gets no text link, because the archive could not read it. A failed
    upload raises, so the run fails loudly instead of listing versions whose text is missing."""
    global _warned_not_configured
    bucket = os.environ.get("MEMORY_BUCKET")
    prefix = os.environ.get("MEMORY_PREFIX")
    if not bucket or not prefix:
        if not _warned_not_configured:
            logger.warning(
                "MEMORY_BUCKET and MEMORY_PREFIX are not set: California's bill text is not stored, "
                "so no text/xml version links are added"
            )
            _warned_not_configured = True
        return False
    _s3_client().put_object(
        Bucket=bucket,
        Key=stored_text_key(prefix, version_id),
        Body=bill_xml.encode("utf-8"),
        ContentType="text/xml; charset=utf-8",
    )
    return True


def add_version_links(fsbill, version, version_name, version_date):
    """The links of one California bill version: the billPdf address people can open (never downloaded by the archive)
    and, when its XML was stored, the `text/xml` link the archive reads."""
    fsbill.add_version_link(
        version_name,
        "{}/billPdf.xhtml?bill_id={}&version={}".format(
            LEGINFO_FACES, version.bill_id, version.bill_version_id
        ),
        media_type="application/pdf",
        date=version_date,
    )
    if store_bill_xml(version.bill_version_id, version.bill_xml):
        fsbill.add_version_link(
            version_name,
            stored_text_address(version.bill_version_id),
            media_type="text/xml",
            date=version_date,
        )
