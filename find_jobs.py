#!/usr/bin/env python3
"""
Finds remote healthcare claims jobs and saves them to jobs.json for the website.
GitHub runs this on a schedule. Nothing personal belongs in this file: it is public.
"""

import hashlib
import html
import http.client
import json
import os
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

# ============================ SETTINGS YOU CAN CHANGE ============================

DAYS_BACK = 14             # only jobs posted within this many days
MIN_HOURLY_PAY = 17.00     # skip jobs whose top pay is below this
KEEP_UNLISTED_PAY = True   # keep jobs that do not show pay

# Words typed into each company's own job search
COMPANY_SEARCHES = [
    "claims", "claims examiner", "claims auditor",
    "coding auditor", "coding quality", "payment integrity", "appeals", "medical billing",
]

# Words typed into the Himalayas remote job board
BOARD_SEARCHES = [
    "medical claims", "claims examiner", "claims analyst", "claims specialist",
    "claims auditor", "medical coding auditor", "payment integrity",
    "claims processor", "medical billing specialist", "disability claims",
]

# Fortune 500 healthcare companies: (name, careers site, site name)
COMPANIES = [
    ("CVS Health / Aetna", "cvshealth.wd1.myworkdayjobs.com", "CVS_Health_Careers"),
    ("The Cigna Group", "cigna.wd5.myworkdayjobs.com", "cignacareers"),
    ("Elevance Health", "elevancehealth.wd1.myworkdayjobs.com", "ANT"),
    ("Centene", "centene.wd5.myworkdayjobs.com", "Centene_External"),
    ("Humana", "humana.wd5.myworkdayjobs.com", "Humana_External_Career_Site"),
    ("McKesson", "mckesson.wd3.myworkdayjobs.com", "External_Careers"),
    ("Cencora", "myhrabc.wd5.myworkdayjobs.com", "Global"),
    ("Cardinal Health", "cardinalhealth.wd1.myworkdayjobs.com", "EXT"),
    ("Labcorp", "labcorp.wd1.myworkdayjobs.com", "External"),
    ("Abbott", "abbott.wd5.myworkdayjobs.com", "abbottcareers"),
]

# Other healthcare companies
OTHER_COMPANIES = [
    ("Devoted Health", "devoted.wd1.myworkdayjobs.com", "Devoted"),
    ("Zenith American Solutions", "zenithamerican.wd5.myworkdayjobs.com", "ZAS"),
    ("Highmark Health", "highmarkhealth.wd1.myworkdayjobs.com", "highmark"),
    ("Health Care Service Corporation", "hcsc.wd1.myworkdayjobs.com", "HCSC_External"),
    ("Voya Financial", "godirect.wd5.myworkdayjobs.com", "voya_jobs"),
]

# UnitedHealth Group and Optum: the job categories to look through on their careers site
UNITED_CATEGORIES = [
    "claims-jobs/34088/81369", "billing-jobs/34088/81367", "business-operations-jobs/34088/81368",
    "medical-and-clinical-operations-jobs/34088/8738624", "regulatory-and-compliance-jobs/34088/8738688",
]

# Companies whose jobs are all collected through the Himalayas board
BOARD_COMPANIES = ["guidewell", "florida-blue", "cotiviti"]

# Skills to look for in each ad: first the ones on the resume, then other tools an ad may want
HAVE = [
    ("Claims processing", r"adjudicat|claims? (processing|examin|analys|review|payment)|process\w* (\w+ ){0,3}claims"),
    ("Appeals and denials", r"appeal|grievance|denial"), ("Coordination of benefits", r"coordination of benefits|\bcob\b|other insurance"),
    ("Medicare", r"\bmedicare\b|\bcms\b"), ("Medicaid", r"medicaid"), ("Subrogation", r"subrogation"),
    ("CPT, ICD-10 and HCPCS codes", r"\bcpt\b|icd-? ?10|hcpcs"), ("CMS-1500 and UB-04", r"cms[- ]?1500|hcfa|\bub[- ]?04"),
    ("Eligibility and benefits", r"eligibility|benefit (plan|determination|coverage|verification)|verif\w+ (\w+ ){0,2}benefits"),
    ("Prior authorization", r"prior auth|pre-?auth|authorizations?\b"), ("Medical records", r"medical records?"), ("Medical necessity", r"medical necessity"),
    ("Provider contracts", r"provider contract|contract (pricing|rates|terms)|fee schedule|reimbursement (polic|method)"),
    ("Adjustments and overpayments", r"overpayment|underpayment|claims? adjustment|reprocess|recover(y|ies)"),
    ("Disability claims", r"\b(short|long)[- ]term disability|disability claims?"), ("HIPAA", r"hipaa"),
    ("Meeting production and quality goals", r"production (standards?|goals?|environment)|productivity|quality (standards?|goals?|metrics)"),
    ("Excel", r"\bexcel\b|microsoft office|ms office"), ("Data entry", r"data entry"), ("Research", r"\bresearch\w*"),
]
EXTRAS = [
    ("Facets", r"\bfacets\b"), ("QNXT", r"\bqnxt\b"), ("Epic", r"\bEpic\b"), ("SQL", r"\bsql\b"), ("Salesforce", r"salesforce"), ("Power BI", r"power ?bi"),
    ("Tableau", r"tableau"), ("Microsoft Access", r"microsoft access|ms access"), ("HEDIS", r"\bhedis\b"), ("DRG", r"\bdrgs?\b"), ("FMLA", r"\bfmla\b"),
    ("3M or Encoder tools", r"encoder|\b3m\b"), ("SAS", r"\bSAS\b"), ("Bachelor's degree", r"bachelor'?s? degree (is )?required|requires? a bachelor"),
]

# A job is skipped if its TITLE contains any of these
SKIP_TITLES = [
    # phone and customer service work
    r"customer (service|care|support|experience|success)", r"call cent(er|re)",
    r"contact cent(er|re)", r"member (service|support|experience)s?", r"\bphone\b", r"\bcsr\b", r"support cent(er|re)",
    r"telephon", r"inbound", r"outbound", r"\bcalls?\b", r"\bsales\b", r"concierge",
    # different level or a different job
    r"\bdirector\b", r"\bmanager\b", r"\bmgr\b", r"\bsupervisor\b", r"\bvp\b", r"vice president",
    r"\bhead of\b", r"\bchief\b", r"\bintern(ship)?\b", r"engineer", r"developer",
    r"architect", r"attorney", r"counsel", r"paralegal", r"actuar", r"data scientist",
    r"physician", r"pharmacist", r"\bnurse\b", r"\brn\b", r"\blpn\b",
    # insurance that is not healthcare
    r"\bauto(mobile)?\b", r"motor vehicle", r"property", r"casualty", r"liability", r"bodily injury",
    r"workers.{0,3} comp", r"\bwc\b", r"homeowner", r"catastrophe", r"\bmarine\b",
    r"\bcargo\b", r"warranty", r"appraiser",
]

# ========================== END OF SETTINGS ======================================

HERE = os.path.dirname(os.path.abspath(__file__))
JOBS_FILE = os.path.join(HERE, "jobs.json")
SEARCHES_FILE = os.path.join(HERE, "searches.txt")

FORTUNE_BOARD_NAMES = re.compile(
    r"\b(unitedhealth|optum|cvs|aetna|cigna|evernorth|elevance|carelon|centene|humana|"
    r"molina|guidewell|florida blue|oscar health|mckesson|cencora|cardinal health|"
    r"labcorp|quest diagnostics|abbott|hca healthcare|tenet healthcare)\b", re.I)

STATES = (
    "Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|"
    "Georgia|Hawaii|Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|"
    "Massachusetts|Michigan|Minnesota|Mississippi|Missouri|Montana|Nebraska|Nevada|"
    "New Hampshire|New Jersey|New Mexico|New York|North Carolina|North Dakota|Ohio|"
    "Oklahoma|Oregon|Pennsylvania|Rhode Island|South Carolina|South Dakota|Tennessee|"
    "Texas|Utah|Vermont|Virginia|Washington|West Virginia|Wisconsin|Wyoming")


# ------------------------------ reading web pages --------------------------------

class SourceError(Exception):
    pass


class OutOfTime(SourceError):
    pass


class TurnOver(SourceError):
    pass


def make_ssl_context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


SSL_CONTEXT = make_ssl_context()
http.client._MAXHEADERS = 1000      # some large sites send more header lines than Python expects
http.client._MAXLINE = 1 << 20


# Seconds between requests, kept apart for each service. They grow if a site says to slow down.
PACES = {}
STARTED = time.time()
TIME_LIMIT = 44 * 60               # stop before GitHub's one hour limit so the results are saved
COMPANY_LIMIT = 9 * 60             # longest turn for one company, so a big one cannot use up the whole search
TURN = {"ends": None}


def take_turn(url):
    """Wait until it is polite to ask this service again."""
    host = urllib.parse.urlsplit(url).netloc
    pace = PACES.setdefault("workday" if "myworkdayjobs" in host else host, {"gap": 1.5, "last": 0.0})
    if time.time() - STARTED > TIME_LIMIT:
        raise OutOfTime("the search ran out of time")
    if TURN["ends"] and time.time() > TURN["ends"]:
        raise TurnOver("has many jobs, so the next search picks up where this one stopped")
    wait = pace["last"] + pace["gap"] - time.time()
    if wait > 0:
        time.sleep(wait)
    pace["last"] = time.time()
    return pace


def get_page(url):
    """The text of an ordinary web page."""
    return get_json(url, page=True)


def get_json(url, body=None, tries=4, page=False):
    headers = {"Accept": "text/html" if page else "application/json", "User-Agent": "ClaimsJobFinder/1.0 (personal job search)"}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    problem = "unknown problem"
    for attempt in range(tries):
        wait = 3 * (attempt + 1)
        pace = take_turn(url)
        try:
            request = urllib.request.Request(url, data=data, headers=headers)
            with urllib.request.urlopen(request, timeout=30, context=SSL_CONTEXT) as reply:
                content = reply.read().decode("utf-8", "replace" if page else "strict")
                return content if page else json.loads(content)
        except urllib.error.HTTPError as error:
            problem = "the site answered with error %s" % error.code
            if error.code == 429:
                pace["gap"] = min(pace["gap"] * 1.5, 6)
                try:
                    wait = min(max(int(error.headers.get("Retry-After") or 0), 30 * (attempt + 1)), 180)
                except ValueError:
                    wait = 30 * (attempt + 1)
                problem = "the site asked the search to slow down"
            elif error.code < 500:
                break
        except http.client.HTTPException as error:   # a reply that was cut short or badly formed
            problem = "the site sent a broken reply (%s)" % type(error).__name__
        except (urllib.error.URLError, OSError) as error:
            problem = str(getattr(error, "reason", error))
            if "CERTIFICATE_VERIFY_FAILED" in problem:
                problem = ("Python is missing its security certificates. On a Mac, open "
                           "Applications > Python and double-click 'Install Certificates.command'")
                break
        except ValueError:
            problem = "the site sent something that is not job data"
            break
        if attempt < tries - 1:
            time.sleep(wait)
    raise SourceError(problem)


def plain_text(markup):
    markup = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", markup or "")
    text = html.unescape(html.unescape(markup or ""))
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


# ------------------------------- deciding on jobs --------------------------------

def extra_searches():
    """Your own searches, one per line in searches.txt."""
    try:
        with open(SEARCHES_FILE, encoding="utf-8-sig") as saved:
            lines = [re.sub(r"\s+", " ", line).strip().lower() for line in saved]
    except OSError:
        return []
    return [line for line in lines if line and not line.startswith("#")][:15]


EXTRA = extra_searches()


def title_fits(title):
    t = title.lower()
    if any(re.search(pattern, t) for pattern in SKIP_TITLES):
        return False
    if any(all(word in t for word in line.split()) for line in EXTRA):
        return True
    if re.search(r"\bclaims?\b", t):
        return True
    if re.search(r"\b(adjudicat\w+|payment integrity)\b", t):
        return True
    worker = re.search(r"\b(auditor|audit|examiner|adjuster|specialist|analyst|reviewer|investigator|processor)\b", t)
    subject = re.search(
        r"\b(coding|coder|medical review|clinical quality|billing|appeals?|grievances?|denials?|"
        r"reimbursement|overpayment|drg|risk adjustment|benefits?|fraud|siu|hedis|"
        r"utilization|provider dispute|revenue cycle|medicare|collections|cob|configuration oversight)\b", t)
    # Auditors and examiners always fit; the healthcare check comes later.
    return bool(worker and (subject or re.search(r"\b(auditor|examiner|adjuster)\b", t)))


HEALTH_WORDS = [
    "medicare", "medicaid", "health plan", "healthcare", "health care", "managed care",
    "icd-10", "icd 10", "cpt", "hcpcs", "patient", "medical claim", "medical coding",
    "medical billing", "medical terminology", "medical record", "hospital", "clinical",
    "provider", "dental claim", "pharmacy", "hipaa", "health insurance claim",
]


def is_healthcare(company, title, text):
    if re.search(r"premium audit", title + " " + text, re.I):   # audits of business insurance, not claims
        return False
    if re.search(r"health|medic|dental|hospital|clinic|blue ?cross|blue ?shield|pharm|patient",
                 company + " " + title, re.I):
        return True
    low = text.lower()
    if re.search(r"disability", title, re.I):
        return True
    return sum(1 for word in HEALTH_WORDS if word in low) >= 3


PHONE_JOB = re.compile(
    r"(inbound|outbound|incoming) (phone |telephone |customer |member |provider )?calls|"
    r"(high|heavy)[- ](call|phone)[- ]?volume|high volume of (inbound |phone )?calls|"
    r"(answer|answers|answering|take|takes|taking|handle|handles|handling) "
    r"(\w+ ){0,3}(phone|telephone|customer|member|provider) calls|"
    r"(call|contact) cent(er|re) (environment|experience)", re.I)

SOME_PHONE = re.compile(
    r"\b(phone calls?|by phone|telephone|telephonic\w*|via phone|pending call|call cent(er|re)|"
    r"customer contact|customer facing|customer-facing)\b", re.I)


def find_pay(text):
    """Return (low, high) hourly pay from the ad's text, or None."""
    money = r"\$\s?(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s?(k\b)?"
    unit = r"(?:\s?(?:/|per|an)?\s?(?:hour|hr|year|yr|annum|annually|hourly|usd))*"
    ranges = []
    for match in re.finditer(money + unit + r"\s?(?:-|–|—|to|and)\s?" + money, text, re.I):
        pair = []
        for number, thousands in ((match.group(1), match.group(2)), (match.group(3), match.group(4))):
            value = float(number.replace(",", ""))
            pair.append(value * 1000 if thousands else value)
        low, high = min(pair), max(pair)
        if 7 <= low and high <= 200:
            ranges.append((low, high))
        elif low >= 14000 and high <= 500000:
            ranges.append((low / 2080, high / 2080))
    if ranges:
        return min(r[0] for r in ranges), max(r[1] for r in ranges)
    single = re.search(money + r"\s?(?:/|per|an)\s?(?:hour|hr)\b", text, re.I)
    if single:
        value = float(single.group(1).replace(",", ""))
        if 7 <= value <= 200:
            return value, value
    return None


def board_pay(job):
    low, high = job.get("minSalary"), job.get("maxSalary")
    if not (low or high) or (job.get("currency") or "USD") != "USD":
        return None
    low, high = float(low or high), float(high or low)
    period = (job.get("salaryPeriod") or "annual").lower()
    hours = {"hourly": 1, "daily": 8, "weekly": 40, "biweekly": 80, "monthly": 173.33}.get(period, 2080)
    return low / hours, high / hours


REMOTE_PLACE = re.compile(r"\bremote\b|work (at|from) home|\bvirtual\b|telecommut|telework", re.I)
REMOTE_TEXT = re.compile(
    r"\b(100%|fully|full[- ]time) remote\b|work virtually full[- ]time|"
    r"\b(is|as) (a |an )?(\w+[- ]){0,2}(remote|work[- ](at|from)[- ]home)\b|"
    r"\bremote (position|role|opportunity|job)\b|may be performed remotely|"
    r"\b(position|role|job) (is|will be) (\w+ )?remote\b", re.I)
OFFICE_TEXT = re.compile(
    r"requires associates to be in[- ]office|this (is a|role is|position is)( a)? hybrid|"
    r"\bnot (a )?remote\b|remote (work )?is not", re.I)


def remote_status(places, remote_type, title, text):
    """Return 'yes', 'maybe' (hybrid near an office) or 'no'."""
    kind = remote_type or ""
    if kind:
        has_remote = REMOTE_PLACE.search(kind)
        if re.search("hybrid", kind, re.I):
            return "maybe" if has_remote else "no"
        if has_remote:
            return "yes"
        return "no"
    if OFFICE_TEXT.search(text):
        return "no"
    if REMOTE_PLACE.search(places + " " + title) or REMOTE_TEXT.search(text):
        return "yes"
    return "no"


CERT = r"(CPC|CCS|RHIA|RHIT|COC|CPMA|CIC)"
CODES = ("AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|"
         "NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY")


CODE_OF = dict(zip(STATES.split("|"), (
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY "
    "NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY").split()))


def states_in(text):
    """Two-letter codes of the states named in some text."""
    # Longest names first, so "West Virginia" is not also read as "Virginia"
    names = re.findall(r"\b(%s)\b" % "|".join(sorted(CODE_OF, key=len, reverse=True)), text)
    return sorted({CODE_OF[n] for n in names})


def state_rules(places, text):
    """Return (states ruled out, only states allowed, states listed) for the website to use."""
    out, only, listed = set(), [], set()
    for found in re.finditer(r"\b(?:excluding|except(?: for)?|not (?:available|eligible|open) (?:in|to)(?: residents of)?) "
                             r"((?:%s)[^.]{0,160})" % STATES, text):
        out.update(states_in(found.group(1)))
    found = re.search(r"\bmust (?:\w+ )?(?:reside|live) (?:in|within)([^.]{0,200})", text, re.I)
    if found and not re.search(r"\b(or|unless|prefer\w*) [^.]*remote", found.group(1), re.I):
        only = states_in(found.group(1))
    commute = re.search(r"candidates not within a (?:reasonable )?commuting distance", text, re.I)
    for place in places:
        here = set(states_in(place)) | set(re.findall(r"\b(%s)\b" % CODES, place))
        if not here:
            listed = set()  # a nationwide listing
            break
        listed |= here
    if commute and listed and not only:
        only = sorted(listed)  # this employer only considers people near the offices it lists
    return sorted(out), only, sorted(listed)


def resume_gaps(title, text):
    """Requirements worth checking before applying."""
    gaps = []
    # Ignore anything that is only "preferred"
    parts = re.split(r"preferred (?:qualifications|skills|education|experience|requirements)|nice to have", text, 1, re.I)
    if len(parts[0]) > 400:
        text = parts[0]
    if re.search(r"\b(registered nurse|RN licen\w+|RN,|LPN|nursing licen\w+|[Nn]urse (?:will|auditor|reviewer)|licensed (?:practical |vocational )?nurse|RN\b[^.]{0,20}(license|licensure|required))", text):
        gaps.append("Ad mentions a nursing license")
    if re.search(r"\b%s\b" % CERT, text) or re.search(r"certified (professional )?coder|coding certification", text, re.I):
        gaps.append("Ad mentions a coding certification")
    years = [int(y) for y in re.findall(r"\b(\d{1,2})\s?(?:\+|or more|plus)?\s*(?:-\s?\d+\s*)?years?[^.;]{0,90}?"
                                        r"(?:claims?|adjudicat|appeals|coding|audit|disability)", text, re.I)]
    if years and max(years) >= 5 and max(years) <= 20:
        gaps.append("Ad mentions %d+ years of related experience" % max(years))
    return gaps


def strong_match(title, gaps):
    return not gaps and bool(re.search(
        r"\bclaims?\b|adjudicat|appeals?\b|overpayment|\bcob\b|payment integrity|disability", title, re.I)) \
        and not re.search(r"\b(lead|principal|litigation|programmer|trainer|epic|sme|subject matter|business analyst|crm|consultant|technical)\b", title, re.I)


def build_notes(text, pay, remote):
    notes = []
    if re.search(r"candidates not within a (?:reasonable )?commuting distance", text, re.I):
        notes.append("You must live within commuting distance of a listed office")
    if re.search(r"in-?\s?person training", text, re.I):
        notes.append("Some in-person training")
    if remote == "maybe":
        notes.append("Hybrid if you live near an office")
    if pay and pay[0] < MIN_HOURLY_PAY:
        notes.append("Pay range starts below $%.0f/hr" % MIN_HOURLY_PAY)
    if SOME_PHONE.search(text):
        notes.append("Ad mentions some phone or customer contact")
    found = re.search(r"((?:must|should) (?:\w+ )?(?:reside|live)[^.]{0,140})", text, re.I)
    if found and re.search(STATES, found.group(1)):
        notes.append("Location rule: " + found.group(1).strip())
    found = re.search(r"\bexcluding ((?:%s)[^.]{0,100})" % STATES, text)
    if found:
        notes.append("Not open in " + found.group(1).strip())
    return notes


def judge(job, text, pay, remote):
    """Fill in and return the job if it passes every rule, otherwise None."""
    if remote == "no" or PHONE_JOB.search(text):
        return None
    if job["posted"] < (date.today() - timedelta(days=DAYS_BACK)).isoformat():
        return None
    if not is_healthcare(job["company"], job["title"], text):
        return None
    if pay is None and not KEEP_UNLISTED_PAY:
        return None
    if pay is not None and round(pay[1], 2) < MIN_HOURLY_PAY:
        return None
    job["pay_low"], job["pay_high"] = (round(pay[0], 2), round(pay[1], 2)) if pay else (None, None)
    gaps = resume_gaps(job["title"], text)
    job["notes"] = gaps + build_notes(text, pay, remote)
    job["out"], job["only"], job["listed"] = state_rules(job.pop("places", []), text)
    job["match"] = strong_match(job["title"], gaps)
    job["needs"] = gaps
    job["skills"] = [name for name, pattern in HAVE if re.search(pattern, text, re.I)]
    job["extras"] = [name for name, pattern in EXTRAS if re.search(pattern, text if name in ("Epic", "SAS") else text.lower())][:6]
    return job


# ------------------------------------ sources ------------------------------------

def days_ago(posted_on):
    """Turn 'Posted 3 Days Ago' into 3. 'Posted 30+ Days Ago' becomes 31."""
    low = (posted_on or "").lower()
    if "today" in low:
        return 0
    if "yesterday" in low:
        return 1
    found = re.search(r"(\d+)(\+?)", low)
    if found:
        return int(found.group(1)) + (1 if found.group(2) else 0)
    return None


def last_day(end):
    """Workday takes an ad down just before its end date, so the day before is the last one."""
    try:
        return (date.fromisoformat((end or "")[:10]) - timedelta(days=1)).isoformat()
    except ValueError:
        return ""


# Ads already read on an earlier run, so each one is only opened once
KNOWN = {"jobs": {}, "no": {}}


def ad_id(*parts):
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:10]


def rules_id():
    """Changes whenever this file or searches.txt does, so every ad is read again under the new rules."""
    with open(os.path.abspath(__file__), "rb") as this_file:
        return hashlib.sha1(this_file.read() + "|".join(EXTRA).encode("utf-8")).hexdigest()[:10]


def search_company(name, host, site, fortune=True):
    base = "https://%s/wday/cxs/%s/%s" % (host, host.split(".")[0], site)
    checked, problems, searches = set(), [], COMPANY_SEARCHES + EXTRA
    for words in searches:
        for offset in range(0, 100, 20):
            try:
                reply = get_json(base + "/jobs", {
                    "appliedFacets": {}, "limit": 20, "offset": offset, "searchText": words})
            except (OutOfTime, TurnOver):
                raise
            except SourceError as error:
                problems.append(str(error))
                break
            postings = reply.get("jobPostings") or []
            for posting in postings:
                path, title = posting.get("externalPath"), posting.get("title") or ""
                if not path or path in checked:
                    continue
                checked.add(path)
                age = days_ago(posting.get("postedOn"))
                if (age is not None and age > DAYS_BACK) or not title_fits(title):
                    continue
                ad = ad_id(host, path)
                if ad in KNOWN["no"]:
                    continue
                if ad in KNOWN["jobs"]:
                    yield dict(KNOWN["jobs"][ad])
                    continue
                try:
                    info = get_json(base + path).get("jobPostingInfo") or {}
                except (OutOfTime, TurnOver):
                    raise
                except SourceError as error:
                    problems.append(str(error))
                    continue
                KNOWN["no"][ad] = date.today().isoformat()  # taken back below if the job passes
                country = (info.get("country") or {}).get("descriptor") or "United States"
                if "United States" not in country or info.get("canApply") is False:
                    continue
                places = [p for p in [info.get("location")] + (info.get("additionalLocations") or []) if p]
                text = plain_text(info.get("jobDescription"))
                posted = info.get("startDate") or (date.today() - timedelta(days=age or 0)).isoformat()
                shown = "; ".join(places[:4]) + (" and %d more" % (len(places) - 4) if len(places) > 4 else "")
                link = info.get("externalUrl") or "https://%s/%s%s" % (host, site, path)
                job = {"title": title, "company": name, "place": shown, "posted": posted[:10],
                       "link": link, "source": name, "via": "Company careers site", "fortune": fortune,
                       "req": info.get("jobReqId") or "", "places": places,
                       "closes": last_day(info.get("endDate")), "ad": ad}
                remote = remote_status(" ".join(places), info.get("remoteType"), title, text)
                job = judge(job, text, find_pay(text), remote)
                if job:
                    del KNOWN["no"][ad]
                    yield job
            # Results come best match first, so a page with nothing suitable means the rest will not fit
            if len(postings) < 20 or not any(title_fits(p.get("title") or "") for p in postings):
                break
        if len(problems) >= 3:
            break
    if problems:
        raise SourceError(problems[-1])


def search_oracle(name, host, fortune):
    """Careers sites that run on Oracle: Molina and EXL."""
    api = "https://%s/hcmRestApi/resources/latest/" % host
    checked, missed = set(), []
    oldest = (date.today() - timedelta(days=DAYS_BACK)).isoformat()
    for words in COMPANY_SEARCHES + EXTRA:
        for offset in range(0, 100, 25):
            reply = get_json(
                api + "recruitingCEJobRequisitions?onlyData=true&expand=requisitionList.secondaryLocations"
                "&finder=findReqs;siteNumber=CX_1,limit=25,offset=%d,keyword=%s,sortBy=POSTING_DATES_DESC"
                % (offset, urllib.parse.quote(words)))
            postings = ((reply.get("items") or [{}])[0]).get("requisitionList") or []
            for posting in postings:
                number, title = str(posting.get("Id") or ""), posting.get("Title") or ""
                posted = (posting.get("PostedDate") or "")[:10]
                if not number or number in checked:
                    continue
                checked.add(number)
                if posted < oldest or not title_fits(title) or posting.get("PrimaryLocationCountry") not in (None, "US"):
                    continue
                setting = posting.get("WorkplaceTypeCode") or ""
                if setting in ("ORA_HYBRID", "ORA_ON_SITE") and name != "Molina Healthcare":
                    continue
                try:
                    items = get_json(api + "recruitingCEJobRequisitionDetails?expand=all&onlyData=true"
                                     "&finder=ById;Id=%%22%s%%22,siteNumber=CX_1" % number).get("items") or []
                except SourceError as error:
                    missed.append(str(error))
                    continue
                if not items:
                    continue
                info = items[0]
                text = plain_text(" ".join(info.get(k) or "" for k in (
                    "ExternalDescriptionStr", "ExternalResponsibilitiesStr", "ExternalQualificationsStr")))
                salary = " ".join(f.get("Value") or "" for f in info.get("requisitionFlexFields") or []
                                  if "salary" in (f.get("Prompt") or "").lower())
                try:
                    closes = datetime.fromisoformat(info.get("ExternalPostedEndDate") or "").astimezone().date().isoformat()
                except ValueError:
                    closes = ""
                place = info.get("PrimaryLocation") or "United States"
                job = {"title": title, "company": name, "place": place, "posted": posted,
                       "link": "https://%s/hcmUI/CandidateExperience/en/sites/CX_1/job/%s" % (host, number),
                       "source": name, "via": "Company careers site", "fortune": fortune, "req": number,
                       "closes": closes}
                # Molina lists its remote jobs as "United States" with no city or state
                remote = "yes" if place == "United States" or setting == "ORA_REMOTE" else remote_status(place, "", title, text)
                job = judge(job, text, find_pay(salary) or find_pay(text), remote)
                if job:
                    yield job
            if len(postings) < 25 or (postings and (postings[-1].get("PostedDate") or "") < oldest):
                break
    if missed:
        raise SourceError(missed[-1])


def search_united():
    """UnitedHealth Group and Optum. Their rules keep programs out of the search pages, so this reads the public category pages."""
    site, seen, problems = "https://careers.unitedhealthgroup.com", set(), []
    for category in UNITED_CATEGORIES:
        for number in range(1, 5):
            page = get_page("%s/category/%s/1%s" % (site, category, "" if number == 1 else "/%d" % number))
            found = re.findall(r'(?is)<a\b[^>]*href="(/job/[^"]+/34088/(\d+))"[^>]*>(.*?)</a>', page)
            if not found and not seen:
                raise SourceError("its page could not be read")
            for path, ad_number, inside in found:
                if ad_number in seen:
                    continue
                seen.add(ad_number)
                heading = re.search(r"(?is)<h\d[^>]*>(.*?)</h\d>", inside)
                title, line = plain_text(heading.group(1) if heading else inside), plain_text(inside)
                if not title_fits(title) or not re.search(STATES, line) or not REMOTE_PLACE.search(line):
                    continue
                ad = ad_id(site, ad_number)
                if ad in KNOWN["no"]:
                    continue
                if ad in KNOWN["jobs"]:
                    yield dict(KNOWN["jobs"][ad])
                    continue
                try:
                    text = plain_text(get_page(site + path))
                except (OutOfTime, TurnOver):
                    raise
                except SourceError as error:
                    problems.append(str(error))
                    continue
                facts = re.search(r"Requisition number:?\s*(\w+)(.*?)Date posted:?\s*(\d{1,2})/(\d{1,2})/(\d{4})", text)
                if not facts:
                    problems.append("a job page could not be read")
                    continue
                KNOWN["no"][ad] = date.today().isoformat()  # taken back below if the job passes
                text = re.split(r"Internal apply", text[facts.start():])[0]
                place = re.search(r"Primary location:?\s*([A-Z][\w. ]+, (?:%s))" % STATES, text)
                job = {"title": title, "company": "UnitedHealth Group / Optum", "place": "Remote" + (" · " + place.group(1) if place else ""),
                       "posted": "%s-%02d-%02d" % (facts.group(5), int(facts.group(3)), int(facts.group(4))), "link": site + path,
                       "source": "UnitedHealth Group / Optum", "via": "Company careers site", "fortune": True, "req": facts.group(1), "ad": ad}
                job = judge(job, text, find_pay(text), "no" if OFFICE_TEXT.search(text) else "yes")
                if job:
                    del KNOWN["no"][ad]
                    yield job
            if len(found) < 15:
                break
    if problems:
        raise SourceError(problems[-1])


def search_board():
    seen = set()
    oldest = (date.today() - timedelta(days=DAYS_BACK)).isoformat()
    searches = [{"q": words} for words in BOARD_SEARCHES + EXTRA] + [{"company": c} for c in BOARD_COMPANIES]
    problems = []
    for search in searches:
        for page in range(1, 6):
            query = dict(search, country="US", sort="recent", page=page)
            try:
                reply = get_json("https://himalayas.app/jobs/api/search?" + urllib.parse.urlencode(query))
            except SourceError as error:
                problems.append(str(error))
                break
            found = reply.get("jobs") or []
            newest_on_page = ""
            for item in found:
                posted = datetime.fromtimestamp(item.get("pubDate") or 0).date().isoformat()
                newest_on_page = max(newest_on_page, posted)
                title, link = html.unescape(item.get("title") or ""), item.get("applicationLink") or item.get("guid")
                key = item.get("guid") or link
                if not link or key in seen:
                    continue
                seen.add(key)
                if posted < oldest or not title_fits(title):
                    continue
                if (item.get("expiryDate") or 9e12) < time.time():
                    continue
                text = plain_text(item.get("description"))
                company = html.unescape(item.get("companyName") or "Unknown company")
                remote = "no" if OFFICE_TEXT.search(text) else "yes"  # this board lists only remote jobs
                job = {"title": title, "company": company,
                       "place": "Remote: " + ", ".join(item.get("locationRestrictions") or ["United States"]),
                       "posted": posted, "link": link, "source": "Himalayas", "via": "Himalayas",
                       "fortune": bool(FORTUNE_BOARD_NAMES.search(company))}
                job = judge(job, text, board_pay(item) or find_pay(text), remote)
                if job:
                    yield job
            if not found or newest_on_page < oldest:
                break
    if problems:
        raise SourceError("%d of %d searches failed (%s)" % (len(problems), len(searches), problems[0]))



def company_id(name):
    """Bring different spellings of one company together."""
    low = name.lower()
    for pattern, common in (
            (r"united ?health|\buhg\b|optum", "unitedhealth"), (r"\bcvs\b|aetna", "cvs"),
            (r"\bfl blue|florida blue|guidewell", "floridablue"), (r"\babb?ott?\b", "abbott"),
            (r"cigna|evernorth", "cigna"), (r"elevance|anthem|carelon", "elevance"),
            (r"\bhca\b", "hca"), (r"\bhcsc\b|health care service corp|luminare", "hcsc"), (r"\bsana\b", "sana"), (r"met ?life", "metlife")):
        if re.search(pattern, low):
            return common
    low = re.sub(r"\b(the|inc|llc|corp\w*|company|group|health|healthcare|solutions)\b", " ", low)
    return re.sub(r"[^a-z0-9]", "", low) or re.sub(r"[^a-z0-9]", "", name.lower())


def job_key(job):
    """Company sites give a job ID, so two openings with one title stay separate."""
    key = company_id(job["company"]) + "|" + re.sub(r"[^a-z0-9]", "", job["title"].lower())
    return key + "|" + job["req"] if job.get("req") else key


def load_saved():
    try:
        with open(JOBS_FILE, encoding="utf-8") as saved:
            data = json.load(saved)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


# -------------------------------------- run --------------------------------------

def main():
    saved = load_saved()
    before, checks = saved.get("jobs") or {}, saved.get("sources") or {}
    cutoff = (date.today() - timedelta(days=DAYS_BACK)).isoformat()
    clock = datetime.now(timezone.utc)
    now = clock.isoformat(timespec="seconds")
    began = saved.get("began") or min([j["found"] for j in before.values()] + [now])
    # Earlier jobs stay listed until their source has been checked again.
    jobs = {k: j for k, j in before.items() if j["posted"] >= cutoff}
    rules = rules_id()
    if saved.get("rules") == rules:
        KNOWN["no"] = {ad: day for ad, day in (saved.get("skipped") or {}).items() if day >= cutoff}
        KNOWN["jobs"] = {j["ad"]: j for j in jobs.values() if j.get("ad")}
    found_now, worked = set(), 0

    # The quick sources run every time. The slower company sites take turns, longest wait first.
    sources = [("Himalayas", search_board), ("UnitedHealth Group / Optum", search_united),
               ("Molina Healthcare", lambda: search_oracle("Molina Healthcare", "hckd.fa.us2.oraclecloud.com", True)),
               ("EXL", lambda: search_oracle("EXL", "fa-ewjt-saasfaprod1.fa.ocs.oraclecloud.com", False))]
    slow = [(c[0], lambda c=c: search_company(*c)) for c in COMPANIES]
    slow += [(c[0], lambda c=c: search_company(*c, fortune=False)) for c in OTHER_COMPANIES]
    sources += sorted(slow, key=lambda source: (checks.get(source[0]) or {}).get("tried") or "")
    waiting = [(name, search, True) for name, search in sources]
    while waiting:
        name, search, again = waiting.pop(0)
        print("Checking %s..." % name, flush=True)
        note = checks.setdefault(name, {})
        finished = False
        TURN["ends"] = time.time() + COMPANY_LIMIT if name != "Himalayas" else None
        try:
            for job in search():
                key = job_key(job)
                if key in found_now:
                    continue
                # The board often repeats a job from a company's own site. Keep the company's copy.
                if job.get("req"):
                    twin = key.rsplit("|", 1)[0]
                    if jobs.pop(twin, None):
                        found_now.discard(twin)
                elif any(k.startswith(key + "|") for k in jobs):
                    continue
                found_now.add(key)
                job["found"] = before.get(key, {}).get("found") or now
                jobs[key] = job
                print("   %s | %s\n      %s" % (job["title"], job["company"], job["link"]), flush=True)
            finished = True
            worked += 1
            note.update(ok=now, tried=now, why="")
        except OutOfTime:
            print("   Out of time. This one and the rest go first on the next run.", flush=True)
            break
        except TurnOver as error:
            print("   Stopped for now: it %s." % error, flush=True)
            note.update(tried=now, why=str(error))
        except SourceError as error:
            if again:
                waiting.append((name, search, False))
                print("   Will try again at the end: %s" % error, flush=True)
            else:
                print("   Not fully checked: %s" % error, flush=True)
            note.update(tried=now, why=str(error))
        except Exception as error:   # whatever goes wrong at one site, carry on with the others
            note.update(tried=now, why="its job data has changed")
            print("   Skipped: this site's data has changed (%r)" % error, flush=True)
        if finished:  # drop jobs this source no longer lists
            jobs = {k: j for k, j in jobs.items() if j["source"] != name or k in found_now}

    names = [name for name, _ in sources]
    checks = {name: checks.get(name) or {} for name in names}
    late = (clock - timedelta(hours=30)).isoformat(timespec="seconds")
    problems = [{"name": n, "why": checks[n].get("why") or "waiting for its turn"} for n in names if (checks[n].get("ok") or "") < late]
    with open(JOBS_FILE, "w", encoding="utf-8") as out:
        json.dump({"searched": now, "began": began, "days": DAYS_BACK, "problems": problems, "extra": EXTRA, "sources": checks,
                   "rules": rules, "skipped": KNOWN["no"], "jobs": jobs}, out, indent=1)
    print("\nDone: %d jobs. %d of %d sources checked this time." % (len(jobs), worked, len(sources)))


if __name__ == "__main__":
    main()
