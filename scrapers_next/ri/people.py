import io

import xlrd
from openpyxl import load_workbook
from spatula import ListPage, SkipItem, URL
from openstates.models import ScrapePerson

# OPEN-1739: the legislature's old member lists are gone (the two .asp pages answer 404, the
# SiteAssets Representatives.xls / Senators.xls were last saved in 2024) and its member pages
# fill their lists by script from a SharePoint list that refuses anonymous requests. The two
# workbooks the vote pages link to are the current roster: one row per seat with district,
# city/town, name, party and e-mail.
HOUSE_URL = URL(
    "https://webserver.rilegislature.gov/HVotes/representatives.xlsx", timeout=30
)
SENATE_URL = URL("https://webserver.rilegislature.gov/SVotes/senators.xls", timeout=30)

OLE_MAGIC = b"\xd0\xcf\x11\xe0"  # old .xls; the House file is .xlsx


def sheet_rows(content):
    if content.startswith(OLE_MAGIC):
        sheet = xlrd.open_workbook(file_contents=content).sheet_by_index(0)
        return [sheet.row_values(i) for i in range(sheet.nrows)]
    return list(load_workbook(io.BytesIO(content)).worksheets[0].values)


class RosterList(ListPage):
    def postprocess_response(self) -> None:
        self.rows = sheet_rows(self.response.content)[1:]  # first row is the header

    def process_page(self):
        yield from self._process_or_skip_loop(self.rows)

    def process_item(self, row):
        district, city_town, name, party, email = row[:5]
        name = str(name or "").strip()
        if name.lower() == "vacant":
            raise SkipItem("vacant seat")
        # take "Senator" / "Representative" off the front
        name = name.split(" ", 1)[1].strip()

        p = ScrapePerson(
            name=name,
            state="ri",
            party=party,  # "Democrat" is normalised to "Democratic" by the model
            district=str(int(district)),
            chamber=self.chamber,
            email=str(email or "").strip(),
        )
        p.extras["City/Town Represented"] = str(city_town or "").strip()
        p.add_source(self.source.url, note="Roster Excel Source")
        return p


class AssemblyList(RosterList):
    source = HOUSE_URL
    chamber = "lower"


class SenList(RosterList):
    source = SENATE_URL
    chamber = "upper"
