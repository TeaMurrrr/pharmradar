"""Explicit (operator-initiated) acquisition. No search path calls this module."""
from datetime import timedelta
from email.utils import parsedate_to_datetime
from http.client import HTTPException
import json
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .store import day, new_run, now, observe, record_data, save_page

US_TRIALS = "ctgov-v2.1"
US_REGISTRATION = "drugsfda-v1"
ADAPTERS = {US_TRIALS:"trial", US_REGISTRATION:"registration"}
PAGE_SIZE = 50

def request_url(adapter, start, until, cursor):
    end = (day(until) - timedelta(days=1)).isoformat()
    if adapter == US_TRIALS:
        fields = "NCTId,BriefTitle,OverallStatus,LastUpdatePostDate,Phase,Condition,InterventionType,InterventionName,InterventionOtherName,LocationCountry"
        params = {"filter.advanced": f'AREA[LastUpdatePostDate]RANGE[{start}, {end}] AND AREA[LocationCountry]"United States"',
                  "pageSize":PAGE_SIZE, "format":"json", "fields":fields, "sort":"LastUpdatePostDate:asc"}
        if cursor:
            params["pageToken"] = cursor
        return "https://clinicaltrials.gov/api/v2/studies?" + urlencode(params)
    params = {"search":f"submissions.submission_status_date:[{start.replace('-','')} TO {end.replace('-','')}]",
              "sort":"application_number:asc","limit":PAGE_SIZE,"skip":cursor or 0}
    return "https://api.fda.gov/drug/drugsfda.json?" + urlencode(params)

def fetch(url):
    request = Request(url, headers={"Accept":"application/json","User-Agent":"Pharmradar/0.1"})
    for attempt in range(3):
        delay = 2 ** attempt
        try:
            with urlopen(request, timeout=25) as response:
                return response.read(), response.status
        except HTTPError as exc:
            if exc.code == 404 and url.startswith("https://api.fda.gov/"):
                body = exc.read()
                if json.loads(body).get("error",{}).get("message","").lower() == "no matches found!":
                    return body, 404
            if (exc.code != 429 and exc.code < 500) or attempt == 2:
                raise
            retry = exc.headers.get("Retry-After")
            if retry:
                try:
                    delay = int(retry) if retry.isdigit() else parsedate_to_datetime(retry).timestamp()-time.time()
                except (ValueError, TypeError, OverflowError):
                    pass
                if delay > 60:
                    raise RuntimeError(f"Источник запросил повтор через {int(delay)} с") from exc
        except (URLError, OSError, HTTPException):
            if attempt == 2:
                raise
        time.sleep(max(0,delay))

def trial_records(page, start, until):
    for study in page["studies"]:
        protocol = study["protocolSection"]
        ident = protocol["identificationModule"]
        locations = protocol.get("contactsLocationsModule",{}).get("locations",[])
        if not any(loc.get("country") == "United States" for loc in locations):
            continue
        phases = protocol.get("designModule",{}).get("phases",[])
        if phases and not set(phases).intersection(("EARLY_PHASE1","PHASE1","PHASE2","NA")):
            continue
        status = protocol["statusModule"]
        posted = status["lastUpdatePostDateStruct"]["date"]
        if not start <= posted < until:
            continue
        interventions = protocol.get("armsInterventionsModule",{}).get("interventions",[])
        drugs = [i for i in interventions if i.get("type") in ("DRUG","BIOLOGICAL") and i.get("name")]
        if not drugs:
            continue
        names = list(dict.fromkeys(i["name"] for i in drugs))
        conditions = protocol.get("conditionsModule",{}).get("conditions",[])
        nct = ident["nctId"]
        phase = "/".join(phases) if phases else "не указана"
        yield dict(key=f"{nct}/{posted}",source="ClinicalTrials.gov",molecule=" / ".join(names),study_id=nct,
                   published=posted, event_date=None, subtitle=nct, type_label="КИ · "+phase,
                   aliases=[*conditions,*[a for i in drugs for a in i.get("otherNames",[])]],
                   summary=f"{ident['briefTitle']} · {status.get('overallStatus','')} · Обновление записи протокола. "
                           "Названия вмешательств взяты из реестра, включая возможные препараты сравнения.",
                   date_note="Дата публикации версии записи. Клиническое событие требует отдельной проверки.",
                   links=[dict(title="Протокол "+nct,url=f"https://clinicaltrials.gov/study/{nct}")])

def fda_records(page, start, until):
    for app in page.get("results",[]):
        number = app["application_number"]
        products = app.get("products",[])
        names = sorted({i["name"] for p in products for i in p.get("active_ingredients",[]) if i.get("name")})
        brands = sorted({p["brand_name"] for p in products if p.get("brand_name")})
        for s in app.get("submissions",[]):
            stamp = s.get("submission_status_date","")
            if not re.fullmatch(r"\d{8}",stamp):
                continue
            action_date = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:]}"
            if not start <= action_date < until:
                continue
            typ, seq, status = s["submission_type"],s["submission_number"],s["submission_status"]
            url = "https://api.fda.gov/drug/drugsfda.json?" + urlencode({"search":f'application_number:"{number}"'})
            label = {"AP":"Одобрение FDA","TA":"Предварительное одобрение FDA"}.get(status,"Действие FDA · "+status)
            yield dict(key="/".join((number,typ,seq,action_date)),source="Drugs@FDA",
                       molecule=" / ".join(names) or "Вещество не указано",study_id=None,event_date=action_date,
                       published=None,subtitle=number,type_label=label,aliases=brands,
                       summary=f"Заявка {number}, {typ} {seq}. Статус {status}. "
                               "Действующие вещества перечислены для заявки в целом. Объём решения проверяется по документу FDA.",
                       date_note="Дата действия FDA. Дата публикации в выгрузке не указана.",
                       links=[dict(title="Запись Drugs@FDA · "+number,url=url)])

def decode_page(adapter, body, status, cursor):
    obj = json.loads(body)
    if not isinstance(obj, dict):
        raise ValueError("Источник вернул JSON неизвестного формата")
    if adapter == US_TRIALS:
        if not isinstance(obj.get("studies"),list):
            raise ValueError("В ответе ClinicalTrials.gov нет списка studies")
        return obj, obj.get("nextPageToken")
    if status == 404 and obj.get("error",{}).get("code") == "NOT_FOUND":
        return {"results":[]}, None
    rows = obj["results"]
    total = int(obj["meta"]["results"]["total"])
    position = int(cursor or 0) + len(rows)
    if not rows and position < total:
        raise ValueError("openFDA вернул пустую промежуточную страницу")
    return obj, str(position) if position < total else None

def sync(db, adapter, start, until, downloader=fetch, *, restart=False):
    """Archive each page. Publish all rows together after the final page validates."""
    if day(start)>=day(until):
        raise ValueError("Конец периода должен быть позже начала")
    kind = ADAPTERS[adapter]
    scope = f"{start}/{until}"
    # Reuse only an interrupted/failed checkpoint for this exact contract.
    with db:
        db.execute("BEGIN IMMEDIATE")
        run = db.execute("""SELECT * FROM runs WHERE adapter=? AND scope=? ORDER BY id DESC LIMIT 1""",
                         (adapter,scope)).fetchone()
        if not restart and run and run["status"] in ("unavailable","interrupted","running"):
            rid = run["id"]
            db.execute("UPDATE runs SET status='running',finished=NULL,note='' WHERE id=?",(rid,))
        else:
            rid = new_run(db,"US",kind,adapter,scope)
        run = db.execute("SELECT * FROM runs WHERE id=?",(rid,)).fetchone()
    seq, cursor = run["last_page"],run["cursor"]
    try:
        while seq == 0 or cursor is not None:
            url = request_url(adapter,start,until,cursor)
            body, code = downloader(url)
            page, next_cursor = decode_page(adapter,body,code,cursor)
            # Validate records before accepting a checkpoint (and before publishing it).
            parse = trial_records if adapter == US_TRIALS else fda_records
            for record in parse(page,start,until):
                record_data(record)
            if next_cursor == cursor and next_cursor is not None:
                raise ValueError("Источник повторил маркер страницы")
            with db:
                db.execute("BEGIN IMMEDIATE")
                current = db.execute("SELECT * FROM runs WHERE id=?",(rid,)).fetchone()
                if current["status"]!="running" or current["last_page"]!=seq:
                    raise RuntimeError("Этот сбор уже продолжил другой процесс")
                if db.execute("SELECT 1 FROM pages WHERE run_id=? AND request=?",(rid,url)).fetchone():
                    raise ValueError("Источник зациклил пагинацию")
                save_page(db,rid,seq+1,body,url,code,next_cursor)
            seq, cursor = seq+1,next_cursor
        with db:
            db.execute("BEGIN IMMEDIATE")
            run = db.execute("SELECT * FROM runs WHERE id=?",(rid,)).fetchone()
            if run["status"]=="complete":
                return rid
            for p in db.execute("""SELECT p.seq,p.http_status,b.body FROM pages p JOIN blobs b USING(sha)
                                WHERE run_id=? ORDER BY seq""",(rid,)):
                obj = json.loads(p["body"])
                parse = trial_records if adapter == US_TRIALS else fda_records
                for record in parse(obj,start,until):
                    observe(db,run,p["seq"],record)
            note = ("Обновления протоколов с центром в США, лекарственными/биологическими вмешательствами "
                    "и ранней, неуказанной или неприменимой фазой." if adapter==US_TRIALS else
                    "Действия в Drugs@FDA по дате статуса заявки. Purple Book отдельно.")
            db.execute("UPDATE runs SET status='complete',note=?,finished=? WHERE id=?",(note,now(),rid))
        return rid
    except (ValueError, KeyError, TypeError, OSError, HTTPException, RuntimeError) as err:
        # Never expose a partly collected new slice to searches.
        with db:
            db.execute("""UPDATE runs SET status=?,finished=?,note=? WHERE id=? AND status='running' AND last_page=?""",
                       ("interrupted" if seq else "unavailable",now(),str(err),rid,seq))
        raise
