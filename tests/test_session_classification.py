"""OPEN-557: every session in the Georgia, Oregon, Virginia and Washington lists says whether it is
regular ("primary") or special.

These four lists left `classification` blank, so api-v3 guessed from the identifier (and guessed
Georgia's "2026_ss" as regular). The import copies each list entry onto the stored session, so the
stored value is only as good as this list. The special sessions below are each legislature's own,
read on 2026-11-17:

* Arkansas (OPEN-1057, read 2026-11-30 from the scraper's own list, no live request): the labels
  the scraper reads from arkleg.state.ar.us/Bills/Search (`_scraped_name`) are "Regular Session",
  "Fiscal Session" or "<Nth> Extraordinary Session". Extraordinary sessions are special; Regular
  and Fiscal sessions are primary (the fiscal session is the regular session of even years). The
  list had marked the 2012, 2014, 2016, 2018 and 2020 Fiscal Sessions special while 2022, 2024 and
  2026 were primary; all are primary now.
* Georgia: the legislature's Session service (webservices.legis.ga.gov GetSessions), the "...EX"
  library sessions named "Special Session".
* Alaska (OPEN-983, read 2026-11-29): the Archive page on akleg.gov (basis/Home/Archive, the page
  get_session_list reads) lists only numbered Legislatures (18th to 34th, two years each), no
  special session, so every session in the scraper's list is regular; the page does not say
  whether a special session is held inside a Legislature, and does not give dates (the scraper's
  are upstream's, not checked here).
* California (OPEN-1161, no live read: the classifications are the scraper's own list, whose
  names read "YYYY-YYYY Regular Session" and "YYYY-YYYY, Nth Special Session"; get_session_list
  matches the two-year "_scraped_name"s against the session menu on leginfo.ca.gov/bilinfo.html):
  every regular entry is primary and the forty special sessions below are special, each with its
  own identifier ("YYYYYYYY Special Session N"). The 2027-2028 entry is switched off, with dates
  from California's own pattern, not read from the legislature's page.
* Colorado (OPEN-1065, read from the scraper's own list on 2026-11-30, no request to the
  legislature): get_session_list reads the session filter on leg.colorado.gov/bills/bill-search,
  and each entry's "_scraped_name" is that label. The labels are "<Year> Regular Session",
  "<Year> Legislative Session" (2014 to 2016), "<Year> First Extraordinary Session" (2012, 2017,
  2020) and "<Year> Extraordinary Session" (2023 to 2025); the five special ones before were
  2012B, 2017B, 2023B, 2024B and 2025B, and 2020B (labelled "2020 First Extraordinary Session",
  2020-11-30 to 2020-12-02) was stored primary by mistake and is now special. 2013A is labelled
  "2013 Regular/Special Session" and stays regular: it is the 2013 regular session (January to
  May 2013, and the scraper's name for it is "2013 Regular Session"); the legislature's own page
  for it was not read, so the "Special" in that label is not confirmed. The dates of 2020B, 2021A,
  2023B, 2024B and 2025B were read from the Senate's own journals and final status sheet on
  2026-12-10 (OPEN-1177; tests/test_co_session_dates.py); the other sessions' dates were not
  checked. Not checked: 2017B's "_scraped_name" reads "8017 ..." (the site's own typo, kept).
* Delaware (OPEN-1058, from the scraper's own saved "_scraped_name"s; no legislature page was
  read, no live request): the billSearchGARefiner menu on legis.delaware.gov (the page
  get_session_list reads) offers only two-year General Assemblies, each labelled like "2024 - 2026
  (GA 153)", and no special session, so every session (GA 140 to 154) is regular. 154 had
  "primary" since OPEN-1033, the other fourteen (140 to 153) had none.
* Hawaii (OPEN-729, read 2026-11-21): the year menu on data.capitol.hawaii.gov
  (session/archives/main.aspx, the page get_session_list reads) offers one entry a year and lists
  no special sessions, and the scraper names each session a "Regular Session", so every session
  is regular. OPEN-748 found the 27 special sessions since 2011 in the legislature's journals
  (data.capitol.hawaii.gov/sessions/journal/Senate/<year>/, each titled "Special Session of
  <year>", "Second Special Session of <year>", ...); since then (Ramon 2026-11-21: "All 28", 27
  on the journals' count) each is a special session of its own, named as its journal names it.
* Idaho (OPEN-724, read 2026-11-20): legislature.idaho.gov/sessioninfo/ names a "First
  Extraordinary Session" in 2015, 2020 and 2022 (and 2000 and 2006, before the scraper's list
  starts); every other session is regular. Since OPEN-753 (read 2026-11-22) every session's dates
  are the "Convened" and "Adjourned" days on legislature.idaho.gov/sessioninfo/sessiondates/.
* Illinois (OPEN-1064, saved labels read 2026-11-30, no live request: ilga.gov is not reachable
  from the Mac): the scraper reads the labels of ilga.gov's GetGeneralAssemblies API ("90th
  General Assembly (1997-1998)" ... "104th General Assembly (2025-2026)"), every one a numbered
  General Assembly and so a regular session; the API names no special session. The four special
  sessions (93rd, 95th, 96th and 100th) are the scraper's own entries, each with its SpecSess
  parameter in bills.py. The "100th General Assembly (2017-2018)" label sat on the special
  100th-special entry and the regular 100th had none; it is on the regular 100th now.
* Iowa (OPEN-741, read 2026-11-21): legis.iowa.gov/legislation/findLegislation (the page
  get_session_list reads) names only two-year General Assemblies (76 to 91) and lists no special
  or extraordinary sessions, which Iowa keeps inside their General Assembly, so every session is
  regular. OPEN-744 found the four extraordinary sessions in the scraper's span in the journals
  (2021-10-05 and 2021-10-28 in General Assembly 89, 2023-07-11 in 90, 2026-10-02 in 91), each
  convened by the Governor's proclamation in an "Extraordinary Session"; since OPEN-745 (Ramon
  2026-11-21: "Separate sessions, own dates") each is a special session of its own, 2021s1,
  2021s2, 2023s1 and 2026s1, though the site lists them under their General Assembly.
* Kansas (OPEN-983, read 2026-11-29): the archive page on kslegislature.gov
  (b2025_26/archive/, the page get_session_list reads) names each session "Regular Sessions"
  (two-year) or "Special Session": 2013, 2016, 2020, 2021 and 2024. 2020 and 2021 are in the
  scraper's list (2020S1, 2021S1), the other three are in ignored_scraped_sessions; every other
  session is regular. The session pages give no dates, so the scraper's dates are upstream's,
  not checked here.
* Kentucky (OPEN-728, read 2026-11-21): apps.legislature.ky.gov/record/pastses.html (the page
  get_session_list reads) names a "Special Session" in 2011, 2012, 2013, 2018, 2019, 2021 and
  2022 and every other entry a "Regular Session"; 2024 to 2026 are current and not on that page.
* Maine (OPEN-739, read 2026-11-21): the LegSession menu on mainelegislature.org
  (LawMakerWeb/advancedsearch.asp, the page get_session_list reads) offers one entry per two-year
  Legislature (121st to 131st, plus "2001-2002"; the current 132nd is not on it yet) and lists no
  special sessions, which Maine keeps inside their Legislature's bill numbering. Since OPEN-747
  (Ramon 2026-11-21: "Separate sessions, own dates") each Legislature's First and Second Regular
  Sessions and each of its special sessions are sessions of their own, as Maine names them on its
  printed bills and in the Laws of Maine; the fourteen special sessions below are listed on the
  Legislative Statistics pages of the Laws of Maine (lldc.mainelegislature.org/Open/Laws/).
* Maryland (OPEN-742, read 2026-11-21): the session menu on mgaleg.maryland.gov
  (mgawebsite/Search/Legislation, the page get_session_list reads) names each session a
  "Regular Session" or a "Special Session"; the six special ones in the scraper's list are
  below (its 2004, 2006 and 2025 special sessions are in ignored_scraped_sessions), every other
  is regular.
* Mississippi (OPEN-730, read 2026-11-21): billstatus.ls.state.ms.us/sessions.htm (the page
  get_session_list reads) names each session a "Regular Session" or an "... Extraordinary
  Session"; the nineteen extraordinary ones below are special, every other is regular (its 2008
  First Extraordinary Session is not in the scraper's list).
* Missouri (OPEN-736, read 2026-11-21): the Senate's journal list (senate.mo.gov/journallist/,
  one page per year) names a "First Extraordinary Session" in 2019, 2020, 2021, 2022 and 2025 and
  a "Second Extraordinary Session" in 2020 and 2025, beside each year's Regular and Veto sessions
  (veto sessions are not separate sessions in the scraper's list); the scraper's own
  "_scraped_name"s, from house.mo.gov's bill list, say the same. Every other session is regular.
* Montana (OPEN-734, read 2026-11-21): the two session endpoints get_session_list reads,
  api.legmt.gov/archive/v1/sessions (sessionTypeDesc "Regular" for 2011 to 2023) and
  api.legmt.gov/legislators/v1/sessions (type REGULAR for 2025 and 2027); its one special session
  in that span, 20172 ("November Special Session", sessionTypeDesc "Special"), is a session of its
  own since OPEN-749, 2017s1; every other session in the list is regular.
* North Dakota (OPEN-721, read 2026-11-20): ndlegis.gov/assembly/ lists only two-year Legislative
  Assemblies, which are regular sessions; it keeps later special sessions inside their assembly.
  Since OPEN-746 (read 2026-11-21) each special session is a session of its own, as the
  legislature's own session pages and journals name it: 62S1 (Nov 2011), 64S1 (Aug 2016), 67S1
  (Nov 2021), 68S1 (Oct 2023), 69S1 (Jan 2026) and 69S2 (Sep 2026).
* New York (OPEN-1088, no live read: the labels are the scraper's own list, 2009-2010 to
  2025-2026): each entry is a two-year "Regular Session" (the scraper's names, one "_scraped_name"
  per odd year, which get_session_list reads from the Senate open-legislation API), and no entry
  is a special session, so all nine are regular. None had a classification before. OPEN-1386 added
  the 2027-2028 entry ("2027 Regular Session", regular) because the Senate API lists "2027" once
  it holds a pre-filed 2027 bill; see also tests/test_ny_sessions.py.
* Connecticut (OPEN-1159, no live read: the scraper's own list, 2011 to 2026, each named "<year>
  Regular Session"): no entry is a special session, so all sixteen are regular. None had a
  classification before. Connecticut has held special sessions in some years that this list does
  not carry; they were NOT checked (the legislature's own list cannot be read from here), so a
  missing special session is not ruled out.
* New Hampshire (OPEN-1158, no live read: the scraper's own list, "2011 Regular Session" to
  "2027 Regular Session"): each entry is a one-year regular session and no entry is a special
  session, so all seventeen are regular. 2021 to 2027 already said primary, 2011 to 2020 had no
  classification. Not confirmed against the General Court's own session list.
* New Jersey (OPEN-1157, no live read: the labels are the "_scraped_name"s in the scraper's own
  list, "2008-2009 Session" to "2026-2027 Session", which get_session_list matches against the
  session list on njleg.state.nj.us/api/downloads/sessions): each entry is a two-year legislature
  named a "Regular Session", and no entry is a special session, so all ten (213 to 222) are
  regular. None had a classification before. Not confirmed against the legislature's own page.
* Oklahoma (OPEN-727, read 2026-11-21): the session menu on webapps.oklegislature.gov
  (WebApplication3/WebForm1.aspx, the page get_session_list reads) names each session "Regular
  Session" or "... Special Session"; the twelve special ones are below, every other is regular.
  Since OPEN-755 (read 2026-11-22) each session runs from its first legislative day to its
  official close in the House and Senate journals (OK_JOURNAL_DATES below).
* Oregon: OLIS (api.oregonlegislature.gov LegislativeSessions), the "S" session keys.
* Rhode Island (OPEN-726, read 2026-11-21): the year menu on status.rilegislature.gov (bill
  history, previous sessions) offers one regular session a year and names no special or
  extraordinary sessions, so every session is regular. Since OPEN-754 (read 2026-11-22) every
  session runs from the first to the last day either chamber sat, on the House and Senate
  Journals pages (rilegislature.gov/journals/), each year one "January Session". Since OPEN-756
  the end is the official close where one is recorded: 2021 closed on 2022-01-04.
* South Carolina (OPEN-983, read 2026-11-29): the session menu on scstatehouse.gov (billsearch,
  the page get_session_list reads) offers only two-year General Assemblies (101st to 127th) and
  no special session, so every session is regular; the page does not say whether a special
  session is held inside a General Assembly, and gives no dates (the scraper's are upstream's,
  not checked here). Its 127th (2027-2028) entry is not in the scraper's list yet.
* South Dakota (OPEN-996, read 2026-11-29): the session list the scraper reads
  (sdlegislature.gov/api/Sessions/, 44 entries) flags each session with SpecialSession: true for
  2011s, 2017s, 2018s, 2020s, 2021r, 2021i and 2025s, false for the rest. 2025s had no
  classification before; every other primary entry had none either. The list gives only a start
  date: 2015, 2021r, 2021i, 2025s and 2026 differ from the scraper's (upstream's, left as they
  are), and 2021r and 2021i overlap. Its 2027 entry (visible since 2026-11-05) is not in the
  scraper's list yet.
* Ohio (OPEN-996, not read today: legislature.ohio.gov answered 403, so no retry): the scraper's
  own list takes its names from the legislature's general-assembly menu, which labels the one
  special session "135th - Special Session (2024)" (135S1) and every other entry a numbered,
  two-year General Assembly. Not confirmed against the legislature's page on 2026-11-29. 135S1
  sits inside the 135th's dates.
* West Virginia (OPEN-996, not read today: wvlegislature.gov gave no response, so no retry): the
  classification is the scraper's own, each entry named "Regular Session" or "Nth Special
  Session" in the list the Bill Status year menu feeds. Not confirmed against the legislature's
  page on 2026-11-29. 20221S (2021-02-10 to 2022-01-11) covers 2021's regular session and three
  other special sessions, and 20222S and 20223S overlap; those dates are upstream's and left.
* Tennessee (OPEN-1067, no live read: the labels are the "_scraped_name"s in the scraper's own
  list, which get_session_list matches against the archive page on capitol.tn.gov and the
  session menu on wapp.capitol.tn.gov/apps/Indexes/BillsByIndex): a "Nth General Assembly" is a
  regular session (107 to 114), every "... Extraordinary Session" is special (109s1, 109s2,
  111S1, 111S2, 112S2, 112S3, 113S1, 114S1, 114S2). All 17 entries already matched, nothing
  changed. The dates and names were not checked here (109s1's label says February 2015, its name
  and dates say 2016: left as upstream has them).
* Texas (OPEN-1061, read from the scraper's own saved labels, no live request): each session's
  "_scraped_name" is the string capitol.texas.gov's cboLegSess menu (the page get_session_list
  reads) shows: "88(R) - 2023" is a regular session and "88(1) - 2023" to "88(4) - 2023" are the
  first to fourth called sessions. The 25 sessions from 81(R) to 90(R) include 15 called ones, below;
  every other is regular. The scraper's names misspell some ordinals ("83nd", "2st"), left as they are.
* Virginia: LIS (lis.virginia.gov GetSessionListAsync), SessionType "Special".
* Washington: leg.wa.gov lists only two-year bienniums, which are regular sessions; its special
  sessions are not separate sessions there.
* Minnesota (OPEN-1153, read from the scraper's own list on 2026-12-01, no request to the
  legislature): the "_scraped_name" labels are the revisor.mn.gov session menu's, "<nth>
  Legislature, <y1>-<y2>" for a biennium and "<nth> Legislature, <year> <nth> Special Session" for
  a special session. Seventeen labels say Special Session (2010 to 2025); seven of them (2019s1,
  2020s1 to s4, 2021s1, 2025s1) were stored primary and are special now. Dates and active flags are
  unchanged.
* Wisconsin (OPEN-1062, read from the scraper's own list on 2026-11-30, no request to the
  legislature): get_session_list reads the session menu on docs.legis.wisconsin.gov/search, whose
  labels are "<Year> Regular Session" and "<Month> <Year> Special Session"; each entry's
  "_scraped_name" is that label. Nine labels are regular and fourteen say "Special Session", and
  every entry's classification already matched its label (no "Extraordinary Session" is in the
  list; the one on the menu, February 2015, is in ignored_scraped_sessions).
* Wyoming (OPEN-752, read 2026-11-22): the session menu on wyoleg.gov/Legislation/<year> names a
  "General Session" in odd years and a "Budget Session" in even years (both regular) and a
  "Special Session" in 2020 and 2021 (and 2004, before the scraper's list starts); the
  legislature's session days (lsoservice.wyoleg.gov/api/Session) flag only those two with a
  specialSessionValue since 2011. Every other session is regular, 2012 included.
"""
import ast
import os

import pytest

SCRAPERS = os.path.join(os.path.dirname(__file__), "..", "scrapers")

SPECIAL = {
    "ca": {
        "19891990 Special Session 1",
        "19911992 Special Session 1",
        "19911992 Special Session 2",
        "19931994 Special Session 1",
        "19951996 Special Session 1",
        "19951996 Special Session 2",
        "19951996 Special Session 3",
        "19951996 Special Session 4",
        "19971998 Special Session 1",
        "19992000 Special Session 1",
        "20012002 Special Session 1",
        "20012002 Special Session 2",
        "20012002 Special Session 3",
        "20032004 Special Session 1",
        "20032004 Special Session 2",
        "20032004 Special Session 3",
        "20032004 Special Session 4",
        "20032004 Special Session 5",
        "20052006 Special Session 1",
        "20052006 Special Session 2",
        "20072008 Special Session 1",
        "20072008 Special Session 2",
        "20072008 Special Session 3",
        "20072008 Special Session 4",
        "20092010 Special Session 1",
        "20092010 Special Session 2",
        "20092010 Special Session 3",
        "20092010 Special Session 4",
        "20092010 Special Session 5",
        "20092010 Special Session 6",
        "20092010 Special Session 7",
        "20092010 Special Session 8",
        "20112012 Special Session 1",
        "20132014 Special Session 1",
        "20132014 Special Session 2",
        "20152016 Special Session 1",
        "20152016 Special Session 2",
        "20232024 Special Session 1",
        "20232024 Special Session 2",
        "20252026 Special Session 1",
    },
    "ga": {"2011_ss", "2018_ss", "2020_ss", "2021_ss", "2023_ss", "2026_ss"},
    "hi": {
        "2011 Special Session",
        "2012 Special Session",
        "2013 Special Session",
        "2013 Second Special Session",
        "2014 Special Session",
        "2015 Special Session",
        "2016 Special Session",
        "2016 Second Special Session",
        "2016 Third Special Session",
        "2017 Special Session",
        "2017 Second Special Session",
        "2017 Third Special Session",
        "2018 Special Session",
        "2018 Second Special Session",
        "2019 Special Session",
        "2019 Second Special Session",
        "2020 Special Session",
        "2020 Second Special Session",
        "2021 Special Session",
        "2021 Second Special Session",
        "2021 Third Special Session",
        "2022 Special Session",
        "2022 Second Special Session",
        "2022 Third Special Session",
        "2023 Special Session",
        "2023 Second Special Session",
        "2024 Special Session",
    },
    "il": {"93rd-special", "95th-special", "96th-special", "100th-special"},
    "ia": {"2021s1", "2021s2", "2023s1", "2026s1"},
    "in": {"2018ss1", "2022ss1"},
    "id": {"2015spcl", "2020spcl", "2022spcl"},
    "ak": set(),
    "co": {"2012B", "2017B", "2020B", "2023B", "2024B", "2025B"},
    "ar": {
        "2013S1",
        "2014S2",
        "2015S1",
        "2016S2",
        "2016S3",
        "2017S1",
        "2018S2",
        "2020S1",
        "2021S1",
        "2021S2",
        "2022S3",
        "2023S1",
        "2024S2",
        "2026S1",
    },
    "de": set(),
    "dc": set(),
    "ks": {"2020S1", "2021S1"},
    "ky": {"2011SS", "2012SS", "2013SS", "2018SS", "2019SS", "2021SS", "2022SS"},
    "md": {"2007s1", "2011s1", "2012s1", "2012s2", "2021s1", "2026s1"},
    "me": {
        "121S1",
        "121S2",
        "122S1",
        "122S2",
        "123S1",
        "125S1",
        "126S1",
        "128S1",
        "128S2",
        "129S1",
        "130S1",
        "130S2",
        "131S1",
        "132S1",
    },
    "ma": set(),  # OPEN-1463: every numbered General Court, 184th to 195th, is a regular session
    "ms": {
        "20091E",
        "20092E",
        "20093E",
        "20101E",
        "20102E",
        "20111E",
        "20131E",
        "20132E",
        "20141E",
        "20142E",
        "20161E",
        "20162E",
        "20171E",
        "20181E",
        "20221E",
        "20241E",
        "20242E",
        "20251E",
        "20261E",
        "20262E",
        "20263E",
    },
    "mo": {"2019S1", "2020S1", "2020S2", "2021S1", "2022S1", "2025S1", "2025S2"},
    "mt": {"2017s1"},
    "nd": {"62S1", "64S1", "67S1", "68S1", "69S1", "69S2"},
    "ok": {
        "2012SS1",
        "2013SS1",
        "2017SS1",
        "2017SS2",
        "2020SS1",
        "2021SS1",
        "2022SS2",
        "2022SS3",
        "2023S1",
        "2023S2",
        "2024S3",
        "2024S4",
    },
    "or": {
        "2008 Special Session",
        "2010 Special Session",
        "2012 Special Session",
        "2013 Special Session",
        "2018 Special Session",
        "2020S1",
        "2020S2",
        "2020S3",
        "2021S1",
        "2021S2",
        "2024S1",
        "2025S1",
    },
    "tx": {
        "811",
        "821",
        "831",
        "832",
        "833",
        "851",
        "871",
        "872",
        "873",
        "881",
        "882",
        "883",
        "884",
        "891",
        "892",
    },
    "va": {
        "2011specialI",
        "2012specialI",
        "2013specialI",
        "2014specialI",
        "2015specialI",
        "2018specialI",
        "2018specialII",
        "2019specialI",
        "2020specialI",
        "2021S2",
        "2022S1",
        "2023S1",
        "2024S1",
        "2026S1",
    },
    "mn": {
        "2010 1st Special Session",
        "2010 2nd Special Session",
        "2011s1",
        "2012s1",
        "2013s1",
        "2015s1",
        "2017s1",
        "2019s1",
        "2020s1",
        "2020s2",
        "2020s3",
        "2020s4",
        "2020s5",
        "2020s6",
        "2020s7",
        "2021s1",
        "2025s1",
    },
    "ny": set(),
    "ct": set(),
    "nh": set(),
    "nj": set(),
    "ri": set(),
    "oh": {"135S1"},
    "sc": set(),
    "tn": {
        "109s1",
        "109s2",
        "111S1",
        "111S2",
        "112S2",
        "112S3",
        "113S1",
        "114S1",
        "114S2",
    },
    "sd": {"2011s", "2017s", "2018s", "2020s", "2021r", "2021i", "2025s"},
    # OPEN-1074 (Vermont, the scraper's own list, no live read): "2018 Special Session" and "2021 Special
    # Session" are the only special sessions; every "YYYY-YYYY Regular Session" is the biennium.
    "vt": {"2018ss1", "2021S1"},
    "wa": set(),
    "wv": {
        "20161S",
        "20171S",
        "20172S",
        "20181S",
        "20182S",
        "20191S",
        "20211S",
        "20212S",
        "20213S",
        "20221S",
        "20222S",
        "20223S",
        "20224S",
        "20231S",
        "20241S",
        "20242S",
    },
    "wi": {
        "December 2009 Special Session",
        "December 2013 Special Session",
        "January 2011 Special Session",
        "January 2014 Special Session",
        "June 2009 Special Session",
        "October 2013 Special Session",
        "September 2011 Special Session",
        "January 2017 Special Session",
        "August 2017 Special Session",
        "January 2018 Special Session",
        "March 2018 Special Session",
        "2021S1",
        "2023S1",
        "2026S1",
    },
    "wy": {"2020S1", "2021S1"},
}


def _sessions(state):
    # Read the list from the source, not by importing the package: some state packages import
    # DDP core modules a plain test image may not have, and the list itself is plain data.
    with open(os.path.join(SCRAPERS, state, "__init__.py")) as f:
        tree = ast.parse(f.read())
    (node,) = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Assign)
        and any(getattr(t, "id", None) == "legislative_sessions" for t in n.targets)
    ]
    # A session switched on by date (OPEN-632, Arizona's 2027) sets "active" or "start_date"
    # from a module constant; those values are read as None, the rest stays plain data.
    return ast.literal_eval(_NamesToNone().visit(node.value))


class _NamesToNone(ast.NodeTransformer):
    def visit_Name(self, node):
        return ast.copy_location(ast.Constant(None), node)

    def visit_UnaryOp(self, node):
        if isinstance(node.operand, ast.Name):
            return ast.copy_location(ast.Constant(None), node)
        return self.generic_visit(node)


@pytest.mark.parametrize("state", sorted(SPECIAL))
def test_every_session_is_classified_as_the_legislature_lists_it(state):
    sessions = _sessions(state)
    assert sessions
    got = {s["identifier"]: s.get("classification") for s in sessions}
    # one entry per identifier: the import keys sessions by identifier, and a dict would hide a
    # duplicate with a different classification
    assert len(got) == len(sessions)
    expected = {i: ("special" if i in SPECIAL[state] else "primary") for i in got}
    assert got == expected
    # every special named above is in the list (a typo here would otherwise pass silently)
    assert SPECIAL[state] <= set(got)


def test_il_general_assembly_labels_are_on_regular_sessions():
    # OPEN-1064: a label naming a numbered General Assembly belongs to the regular session of that
    # number, never to its special session.
    for s in _sessions("il"):
        label = s.get("_scraped_name", "")
        if "General Assembly" in label:
            assert s["classification"] == "primary", s["identifier"]
            assert label.startswith(s["identifier"].split("-")[0]), s["identifier"]
            assert not s["identifier"].endswith("-special"), s["identifier"]


def test_tx_classification_follows_the_legislatures_label():
    # OPEN-1061: independent of the SPECIAL table, the label the scraper saved from the legislature's
    # session menu decides: "NN(R) - YYYY" is regular, "NN(k) - YYYY" (k a number) a called session.
    import re

    sessions = _sessions("tx")
    for s in sessions:
        m = re.fullmatch(r"(\d+)\((R|\d)\) - (\d{4})", s["_scraped_name"])
        assert m, s["_scraped_name"]
        assert s["classification"] == ("primary" if m.group(2) == "R" else "special")
    assert len(sessions) == 25


def test_ri_sessions_do_not_overlap_and_end_after_they_start():
    # OPEN-754: each Rhode Island session is one year's sitting days, so none ends before it
    # starts and no two overlap (a session's later sittings, as in Dec 2020, stay inside it).
    # OPEN-756: 2021 officially closed on 2022-01-04, the day 2022 opened (both chambers' last
    # 2021 journals); that pair shares that one day, and no other pair shares any.
    closes_on_next_opening = {("2021", "2022"): "2022-01-04"}
    sessions = sorted(_sessions("ri"), key=lambda s: s["start_date"])
    for s in sessions:
        assert s["start_date"] <= s["end_date"], s["identifier"]
    for a, b in zip(sessions, sessions[1:]):
        pair = (a["identifier"], b["identifier"])
        if pair in closes_on_next_opening:
            shared = closes_on_next_opening[pair]
            assert a["end_date"] == b["start_date"] == shared, pair
        else:
            assert a["end_date"] < b["start_date"], pair


def test_vt_every_session_starts_before_it_ends():
    # OPEN-1074
    for s in _sessions("vt"):
        assert s["start_date"] <= s["end_date"], s["identifier"]


def _vt_primary_pairs():
    primary = sorted(
        (s for s in _sessions("vt") if s["classification"] == "primary"),
        key=lambda s: s["start_date"],
    )
    return list(zip(primary, primary[1:]))


def test_vt_primary_sessions_do_not_overlap():
    # OPEN-1074: Vermont's regular sessions are two-year bienniums; none may start before the previous
    # one has ended.
    for a, b in _vt_primary_pairs():
        assert a["end_date"] < b["start_date"], (a["identifier"], b["identifier"])


def test_vt_biennium_end_dates_are_the_journals_sine_die_dates():
    # OPEN-1074, read 2026-12-04: hj240617.pdf + sj240617.pdf (both chambers sine die 2024-06-17) and
    # hj260529.pdf (House sine die 2026-05-29).
    ends = {s["identifier"]: s["end_date"] for s in _sessions("vt")}
    assert ends["2023-2024"] == "2024-06-17"
    assert ends["2025-2026"] == "2026-05-29"


# Sessions the upstream lists had the wrong way round, each checked against the
# legislature's own record of that session (2026-11-17, Wyoming 2026-11-22).
CORRECTED = [
    # azleg.gov: "Fifty-first Legislature - First Special Session" (June 2013)
    ("az", "51st-1st-special", "special"),
    # azleg.gov: "Fifty-fifth Legislature - Second Regular Session" (2022)
    ("az", "55th-2nd-regular", "primary"),
    # flsenate.gov: Journal of the Senate, Special Session A (May 2021)
    ("fl", "2021A", "special"),
    # legis.la.gov: 2023 First Extraordinary Session (231ES)
    ("la", "2023s1", "special"),
    # nebraskalegislature.gov: 102nd Legislature, First Special Session (November 2011)
    ("ne", "102S1", "special"),
    # palegis.us: First Special Session of 2023-2024 (called for January 9, 2023)
    ("pa", "2023-2024S1", "special"),
    # wyoleg.gov/Legislation/2012: "Legislation - 2012 Budget Session" (Feb 13 to Mar 9, 2012);
    # OPEN-752, upstream had it special
    ("wy", "2012", "primary"),
]


@pytest.mark.parametrize("state,identifier,classification", CORRECTED)
def test_corrected_sessions(state, identifier, classification):
    (session,) = [s for s in _sessions(state) if s["identifier"] == identifier]
    assert session["classification"] == classification


# OPEN-752 (Wyoming), OPEN-753 (Idaho), OPEN-791 (Missouri): regular and special sessions are
# separate, each with its own dates, so no regular session's dates may cover a special session's.
@pytest.mark.parametrize("state", ["id", "mo", "wy"])
def test_no_regular_session_covers_a_special_session(state):
    sessions = _sessions(state)
    regular = [s for s in sessions if s["classification"] == "primary"]
    for special in (s for s in sessions if s["classification"] == "special"):
        for r in regular:
            assert (
                r["end_date"] < special["start_date"]
                or special["end_date"] < r["start_date"]
            ), (r["identifier"], special["identifier"])


# OPEN-755 (Oklahoma): each session's first legislative day and its official close (sine die,
# including one set by concurrent resolution; for a special session that expired with its
# Legislature, the first chamber's sine die, else the last day either chamber met; Ramon
# 2026-11-22) in the House Journals (former.okhouse.gov) and Senate Journals (oksenate.gov/calendar/journals),
# read 2026-11-22; 2027 from the House's published schedule (okhouse.gov/leg_deadlines).
# OPEN-758: one regular session per year since, each year's own first day and close.
# Oklahoma is not in the no-overlap test above (Ramon 2026-11-22, "Keep true dates"): its special
# sessions ran alongside regular ones (2018, 2020, 2022, 2023, 2024). 2012SS1 is not pinned: neither chamber
# lists a journal for it, so its dates are upstream's, unchecked.
OK_JOURNAL_DATES = {
    "2011": ("2011-01-04", "2011-05-27"),
    "2012": ("2012-02-06", "2012-05-25"),
    "2013": ("2013-01-08", "2013-05-24"),
    "2014": ("2014-02-03", "2014-05-23"),
    "2013SS1": ("2013-09-03", "2013-09-09"),
    "2015": ("2015-01-06", "2015-05-22"),
    "2016": ("2016-02-01", "2016-05-27"),
    "2017SS1": ("2017-09-25", "2017-11-17"),
    "2017SS2": ("2017-12-18", "2018-04-19"),
    "2017": ("2017-01-03", "2017-05-26"),
    "2018": ("2018-02-05", "2018-05-03"),
    "2019": ("2019-01-08", "2019-05-31"),
    "2020SS1": ("2020-04-06", "2020-05-30"),
    "2020": ("2020-02-03", "2020-05-29"),
    "2021": ("2021-01-05", "2021-05-27"),
    "2022": ("2022-02-07", "2022-05-27"),
    "2021SS1": ("2021-11-15", "2021-11-26"),
    "2022SS2": ("2022-05-18", "2022-10-14"),
    "2022SS3": ("2022-06-13", "2022-06-15"),
    "2023": ("2023-01-03", "2023-05-26"),
    "2023S1": ("2023-05-17", "2023-07-31"),
    "2023S2": ("2023-10-03", "2023-10-03"),
    "2024": ("2024-02-05", "2024-05-30"),
    "2024S3": ("2024-01-29", "2024-05-20"),
    "2024S4": ("2024-06-12", "2024-07-15"),
    "2025": ("2025-01-07", "2025-05-30"),
    "2026": ("2026-02-02", "2026-05-14"),
    # OPEN-1266: the regular session meets the first Monday in February (Okla. Const. art. V, sec. 26); January 5 is the
    # organizational day; the last Friday in May is the sine die limit
    "2027": ("2027-02-01", "2027-05-28"),
}


def test_ok_session_dates_match_the_journals():
    got = {s["identifier"]: (s["start_date"], s["end_date"]) for s in _sessions("ok")}
    assert set(got) == set(OK_JOURNAL_DATES) | {"2012SS1"}
    assert {i: got[i] for i in OK_JOURNAL_DATES} == OK_JOURNAL_DATES


# OPEN-766 (Wyoming): each session ends on its last working day (Ramon 2026-11-22, "Use the last
# working day"), the day both chambers last met and moved to adjourn, in the House and Senate
# Digests (wyoleg.gov/<year>/HouseDigest.pdf, SenateDigest.pdf, to 2022) and Journals
# (HouseJournal.pdf, SenateJournal.pdf, from 2023), read 2026-11-22. Both chambers agree in every
# year (the 2011 Senate's thirty-seventh-day heading misprints March 1; its title page and the
# House say March 3). In 2011-2015 and 2017 only the governor's signings and chapter numbers are
# dated between this day and the numbered-day calendar's last day, the old end.
WY_LAST_WORKING_DAY = {
    "2011": "2011-03-03",
    "2012": "2012-03-08",
    "2013": "2013-02-27",
    "2014": "2014-03-06",
    "2015": "2015-03-06",
    "2016": "2016-03-04",
    "2017": "2017-03-03",
    "2018": "2018-03-15",
    "2019": "2019-02-28",
    "2020": "2020-03-12",
    "2020S1": "2020-05-16",
    "2021": "2021-04-07",
    "2021S1": "2021-11-03",
    "2022": "2022-03-11",
    "2023": "2023-03-03",
    "2024": "2024-03-08",
    "2025": "2025-03-06",
    "2026": "2026-03-11",
    # OPEN-1266: 2027 is SCHEDULED, not yet a last working day: Day 38 of the legislature's own tentative schedule
    # (wyoleg.gov/docs/SessionSchedule.pdf, read 2026-12-03; two more days are available); replace with the day both
    # chambers last met after the session
    "2027": "2027-03-10",
}


def test_wy_sessions_end_on_the_last_working_day():
    got = {s["identifier"]: s["end_date"] for s in _sessions("wy")}
    assert got == WY_LAST_WORKING_DAY


def test_co_classification_follows_the_scraped_label():
    # OPEN-1065: the label the scraper stored from the legislature's filter (not the identifier)
    # decides. An unrecognised label fails, so new wording gets looked at rather than read as
    # regular; 2013A ("Regular/Special") is the one regular session whose label says "Special".
    for s in _sessions("co"):
        label = s["_scraped_name"]
        if s["identifier"] == "2013A":
            assert label == "2013 Regular/Special Session"
            special = False
        elif label.endswith("Extraordinary Session"):
            special = True
        else:
            assert label.endswith(("Regular Session", "Legislative Session")), label
            special = False
        assert s["classification"] == ("special" if special else "primary"), label


def test_wi_classification_follows_the_legislatures_own_label():
    # OPEN-1062: the label the scraper reads from the legislature's menu is the source; compare each
    # entry with its label, not with the identifier (which is a bare year or "2021S1" for later ones)
    for s in _sessions("wi"):
        label = s["_scraped_name"]
        special = "Special Session" in label or "Extraordinary Session" in label
        assert s["classification"] == ("special" if special else "primary"), label
        assert special or label.endswith("Regular Session"), label


def test_mn_classification_follows_the_scraped_label():
    # OPEN-1153: the label the scraper reads from revisor.mn.gov's session menu ("<nth> Legislature,
    # <years>" or "<nth> Legislature, <year> <nth> Special Session") decides, not the identifier.
    # An unrecognised label fails so new wording is looked at. Seven special sessions (2019s1,
    # 2020s1 to s4, 2021s1, 2025s1) were stored primary before.
    sessions = _sessions("mn")
    assert len(sessions) == 27
    for s in sessions:
        label = s["_scraped_name"]
        special = "Special Session" in label
        assert special or label.split(", ")[1].count("-") == 1, label
        assert s["classification"] == ("special" if special else "primary"), label


def test_in_classification_follows_the_scraped_label():
    # OPEN-1086: the label the scraper reads from Indiana's own sessions list ("First/Second Regular Session ...",
    # "Special Session ...") decides, not the identifier. An unrecognised label fails so new wording is looked at.
    sessions = _sessions("in")
    assert len(sessions) == 21
    for s in sessions:
        label = s["_scraped_name"]
        if label.startswith("Special Session"):
            special = True
        else:
            assert label.startswith(
                ("First Regular Session", "Second Regular Session")
            ), label
            special = False
        assert s["classification"] == ("special" if special else "primary"), label


# OPEN-983 (Kansas): each special session's own dates, from sources that are not the legislature's blocked
# site (read 2026-12-02, no request to kslegislature.gov): 2020 Special Session convened 2020-06-03 and
# adjourned sine die 2020-06-04 (Secretary of State's "2020 Session Laws & Special Session" and the chambers'
# daily journals of 2020-06-03 and 2020-06-04); 2021 Special Session commenced and adjourned 2021-11-22
# (Kansas Legislative Research Department, "2021 Summary Final special session"). The list had 2020S1
# starting in 2019 and 2021S1 ending the day before it started. The regular sessions' own dates are
# upstream's and not checked here (2015-2016 starts 2013-01-14, a copy of the previous session's). Kansas
# sits a special session inside the legislature's own two-year session (2021S1 is inside 2021-2022), so the no-regular-covers-special test above does not apply to it.
KS_SPECIAL_DATES = {
    "2020S1": ("2020-06-03", "2020-06-04"),
    "2021S1": ("2021-11-22", "2021-11-22"),
}


def test_ks_special_sessions_have_their_own_sourced_dates():
    got = {s["identifier"]: (s["start_date"], s["end_date"]) for s in _sessions("ks")}
    assert {i: got[i] for i in KS_SPECIAL_DATES} == KS_SPECIAL_DATES


# OPEN-1576 (Kansas): the 2025-2026 regular session's official close. The House Journal of 2026-04-10
# (kslegislature.gov, b2025_26 journals, read 2026-12-11) says "I do now declare the House adjourned sine die"
# and the Governor's veto-message entry says "The Legislature having adjourned sine die on April 10, 2026".
# OPEN-1576 part 2: 2015-2016 starts 2015-01-12 ("First day of 2015 session; convene at 2:00 p.m." under "Monday,
# January 12th", the legislature's 2015 deadlines calendar) and the 2027-2028 entry starts 2027-01-11 ("2027 KANSAS
# LEGISLATIVE SESSION Starts January 11, 2027", kslegislature.gov notice); both read 2026-12-11. No page states the
# 2027-2028 end; core's schema requires an end_date, so 2028-12-31 is a labelled PLACEHOLDER (see the entry).
def test_ks_2025_2026_ends_at_the_sine_die_of_2026_04_10():
    got = {s["identifier"]: (s["start_date"], s["end_date"]) for s in _sessions("ks")}
    assert got["2025-2026"] == ("2025-01-13", "2026-04-10")


def test_ks_2015_2016_start_and_2027_2028_entry_are_the_sourced_ones():
    got = {s["identifier"]: s for s in _sessions("ks")}
    assert got["2015-2016"]["start_date"] == "2015-01-12"
    new = got["2027-2028"]
    assert (new["start_date"], new["end_date"], new["classification"]) == (
        "2027-01-11",
        "2028-12-31",  # placeholder, not a stated date
        "primary",
    )
    assert new["active"] is False


def test_ks_every_session_starts_on_or_before_it_ends():
    for s in _sessions("ks"):
        assert s["start_date"] <= s["end_date"], s["identifier"]


# OPEN-1288 (Texas): the Legislative Reference Library's session table, read 2026-12-04
# (lrl.texas.gov/sessions/sessionYears.cfm and sessionSnapshot.cfm?legSession=89-0, 89-1, 89-2). The 90th is
# scheduled, not yet convened; its start is the SESSION_90R_START constant (the entry reads it by name).
TX_LRL_DATES = {
    "89R": ("2025-01-14", "2025-06-02"),
    "891": ("2025-07-21", "2025-08-15"),
    "892": ("2025-08-15", "2025-09-04"),
    "90R": (None, "2027-05-31"),
}


def test_tx_recent_sessions_match_the_legislative_reference_library():
    got = {s["identifier"]: (s["start_date"], s["end_date"]) for s in _sessions("tx")}
    assert {i: got[i] for i in TX_LRL_DATES} == TX_LRL_DATES
    with open(os.path.join(SCRAPERS, "tx", "__init__.py")) as f:
        tree = ast.parse(f.read())
    consts = {
        t.id: n.value.value
        for n in ast.walk(tree)
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant)
        for t in n.targets
        if isinstance(t, ast.Name)
    }
    (entry,) = [
        d
        for n in ast.walk(tree)
        if isinstance(n, ast.Dict)
        for k, d in [(n, n)]
        if any(
            isinstance(kk, ast.Constant)
            and kk.value == "identifier"
            and isinstance(v, ast.Constant)
            and v.value == "90R"
            for kk, v in zip(n.keys, n.values)
        )
    ]
    start = dict(zip([k.value for k in entry.keys], entry.values))["start_date"]
    assert isinstance(start, ast.Name)
    assert consts[start.id] == "2027-01-12"


def test_wi_2027_regular_session_is_listed_but_switched_off():
    # OPEN-1377: the 2027-2028 entry exists, is primary, and is inactive; the 2025 entry stays the
    # active regular session. Its dates are unconfirmed placeholders (see the comment in scrapers/wi).
    by_id = {s["identifier"]: s for s in _sessions("wi")}
    new = by_id["2027"]
    assert new["name"] == "2027-2028 Regular Session"
    assert new["_scraped_name"] == "2027 Regular Session"
    assert new["classification"] == "primary"
    assert new["active"] is False
    # placeholders: update both when the legislature's own calendar confirms them
    assert (new["start_date"], new["end_date"]) == ("2027-01-04", "2028-12-31")
    assert by_id["2025"]["active"] is True


def test_ny_2027_2028_is_listed_as_a_regular_session():
    # OPEN-1386: the Senate API lists "2027" once it holds a pre-filed bill, and the session needs
    # an explicit classification like the nine before it.
    (s,) = [s for s in _sessions("ny") if s["identifier"] == "2027-2028"]
    assert s["_scraped_name"] == "2027"
    assert s["classification"] == "primary"


# OPEN-1455 (Colorado): the 2027 Regular Session is added before leg.colorado.gov lists it. Its first day
# is the Legislative Council Staff's "General Assembly Convenes" date (HJR26-1031), January 11, not the
# constitutional default (second Wednesday, January 13). The end date is a placeholder (120th legislative day).
def test_co_2027_regular_session_entry():
    sessions = _sessions("co")
    (entry,) = [s for s in sessions if s["identifier"] == "2027A"]
    assert entry["_scraped_name"] == "2027 Regular Session"
    assert entry["classification"] == "primary"
    assert entry["end_date"] == "2027-05-10"
    # the start date and both "active" flags come from SESSION_2027_START / SESSION_2027_STARTED
    with open(os.path.join(SCRAPERS, "co", "__init__.py")) as f:
        tree = ast.parse(f.read())
    consts = {
        t.id: n.value.value
        for n in ast.walk(tree)
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant)
        for t in n.targets
        if isinstance(t, ast.Name)
    }
    assert consts["SESSION_2027_START"] == "2027-01-11"
    # 2026A is the only other session whose "active" the date can flip
    assert [s["identifier"] for s in sessions][-2:] == ["2026A", "2027A"]
    assert entry["start_date"] is None  # read by name, not a literal


def test_co_2027_switch_is_wired_to_the_start_date():
    # The package cannot be imported in a plain test image, so read the wiring from the source: the flag
    # is scrapable_from(SESSION_2027_START), 2027A is active exactly when it is true and 2026A exactly
    # when it is not. The date logic itself (before / on / after the day) is tested for scrapable_from.
    with open(os.path.join(SCRAPERS, "co", "__init__.py")) as f:
        tree = ast.parse(f.read())
    (flag,) = [
        n.value
        for n in ast.walk(tree)
        if isinstance(n, ast.Assign)
        and any(getattr(t, "id", None) == "SESSION_2027_STARTED" for t in n.targets)
    ]
    assert ast.unparse(flag) == "scrapable_from(SESSION_2027_START)"
    got = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Dict):
            d = {
                k.value: v
                for k, v in zip(n.keys, n.values)
                if isinstance(k, ast.Constant)
            }
            if (
                "identifier" in d
                and "active" in d
                and getattr(d["identifier"], "value", None) in ("2026A", "2027A")
            ):
                got[d["identifier"].value] = ast.unparse(d["active"])
    assert got == {"2026A": "not SESSION_2027_STARTED", "2027A": "SESSION_2027_STARTED"}


# OPEN-1456 (Mississippi): the 2027 Regular Session switches on at its first day, 2027-01-05 (the
# legislature's own 2027 timetable, billstatus.ls.state.ms.us/htms/timetable2027.pdf), and the three 2026
# sessions switch off the same day, so the weekly run scrapes 2027 and stops re-walking 2026.
def _ms_source_tree():
    with open(os.path.join(SCRAPERS, "ms", "__init__.py")) as f:
        return ast.parse(f.read())


def test_ms_2027_regular_session_entry():
    sessions = _sessions("ms")
    (entry,) = [s for s in sessions if s["identifier"] == "2027"]
    assert entry["_scraped_name"] == "2027 Regular Session"
    assert entry["classification"] == "primary"
    assert entry["end_date"] == "2027-04-04"  # sine die, the 90th day
    consts = {
        t.id: n.value.value
        for n in ast.walk(_ms_source_tree())
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant)
        for t in n.targets
        if isinstance(t, ast.Name)
    }
    assert consts["SESSION_2027_START"] == "2027-01-05"
    assert entry["start_date"] is None  # read by name, not a literal


def test_ms_2027_switch_is_wired_to_the_start_date():
    tree = _ms_source_tree()
    (flag,) = [
        n.value
        for n in ast.walk(tree)
        if isinstance(n, ast.Assign)
        and any(getattr(t, "id", None) == "SESSION_2027_STARTED" for t in n.targets)
    ]
    assert ast.unparse(flag) == "scrapable_from(SESSION_2027_START)"
    got = {}
    start = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Dict):
            d = {
                k.value: v
                for k, v in zip(n.keys, n.values)
                if isinstance(k, ast.Constant)
            }
            if "identifier" in d and "active" in d:
                got[d["identifier"].value] = ast.unparse(d["active"])
                if "start_date" in d:
                    start[d["identifier"].value] = ast.unparse(d["start_date"])
    # exactly these five sessions are date-flipped; every older session stays a literal False
    flipped = {k: v for k, v in got.items() if v != "False"}
    assert flipped == {
        "2026": "not SESSION_2027_STARTED",
        "20261E": "not SESSION_2027_STARTED",
        "20262E": "not SESSION_2027_STARTED",
        "20263E": "not SESSION_2027_STARTED",
        "2027": "SESSION_2027_STARTED",
    }
    assert start["2027"] == "SESSION_2027_START"
