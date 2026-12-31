"""Standalone TMF dashboard. Python 3.10+, standard library only."""
import argparse,calendar,csv,io,json,math,os,time
from datetime import date,datetime,timedelta,timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request,urlopen
from urllib.error import URLError
ROOT=Path(__file__).resolve().parent
DB=ROOT/'data/tmf.csv'
OUT=ROOT/'docs/index.html'
ORG=['外資及陸資','投信','自營商']
FIELDS='date foreign trust dealer oi taiex'.split()
BASE='https://www.taifex.com.tw/cht/3/'
TWSE='https://www.twse.com.tw/rwd/zh/afterTrading/FMTQIK'
def require(test,msg):
    if not test: raise ValueError(msg)
def get(url,params,post):
    query=urlencode(params)
    req=Request(url if post else url+'?'+query,data=query.encode() if post else None,
        headers={'User-Agent':'Mozilla/5.0 (compatible; TMFDaily/1.0)','Accept':'*/*'})
    for delay in [1,3,7,None]:
        try:
            with urlopen(req,timeout=40) as r:
                raw=r.read()
                require(len(raw)>0,'Empty response from '+url)
                return raw
        except (URLError,OSError,ValueError):
            if delay is None:raise
            time.sleep(delay)
def csv_rows(blob,fields):
    try:text=blob.decode('utf-8-sig')
    except UnicodeDecodeError:text=blob.decode('cp950')
    reader=csv.DictReader(io.StringIO(text,newline=''))
    require(reader.fieldnames and set(fields)<=set(x.strip() for x in reader.fieldnames),'Unexpected CSV headers')
    for r in reader:
        yield {k.strip(): (v or '').strip() for k,v in r.items() if k}
def day(s):return datetime.strptime(s,'%Y/%m/%d').date().isoformat()
def number(s):return int(s.replace(',',''))
def institutions(blob):
    m={}
    for r in csv_rows(blob,['日期','商品名稱','身份別','多方未平倉口數','空方未平倉口數','多空未平倉口數淨額']):
        if r['商品名稱'] not in ('微型臺指期貨','微型台指期貨') or r['身份別'] not in ORG:continue
        d=day(r['日期']);party=r['身份別'];v=number(r['多空未平倉口數淨額'])
        require(number(r['多方未平倉口數'])-number(r['空方未平倉口數'])==v,'net mismatch '+d)
        require(party not in m.setdefault(d,{}),'duplicate party '+d)
        m[d][party]=v
    require(all(len(v)==3 for v in m.values()),'missing party')
    return {k:[r[n] for n in ORG] for k,r in m.items()}
def open_interest(blob):
    groups={}
    for r in csv_rows(blob,['交易日期','契約','到期月份(週別)','交易時段','未沖銷契約數']):
        code=r['到期月份(週別)']
        if r['契約']!='TMF' or r['交易時段']!='一般' or not code.isdigit():continue
        d=day(r['交易日期']);v=number(r['未沖銷契約數'])
        require(v>=0 and code not in groups.setdefault(d,{}),'invalid or repeated expiry '+d)
        groups[d][code]=v
    # TMF contract specifications: three serial and three subsequent quarterly months.
    for d,months in groups.items():
        require(len(months)==6 and all(len(k)==6 and 1<=int(k[4:])<=12 for k in months),
                'Expected six distinct TMF delivery months on '+d)
    return {d:sum(v.values()) for d,v in groups.items()}
def prices(blob):
    obj=json.loads(blob.decode('utf-8-sig'))
    require(obj.get('stat')=='OK','TWSE data unavailable')
    field=next(i for i,k in enumerate(obj['fields']) if '加權股價指數' in k)
    prices={}
    for r in obj['data']:
        y,m,d=map(int,r[0].split('/'))
        key=date(y+1911,m,d).isoformat()
        require(key not in prices,'duplicate index '+key)
        prices[key]=float(str(r[field]).replace(',',''))
    return prices
def valid(k,r):
    date.fromisoformat(k)
    require(len(r)==5 and all(type(v)==int for v in r[:4]) and r[3]>0 and math.isfinite(r[4]) and r[4]>0 and abs(sum(r[:3]))<=r[3],'invalid row '+k)
def month_data(start,end,fetch=get):
    dates={'queryStartDate':start.strftime('%Y/%m/%d'),'queryEndDate':end.strftime('%Y/%m/%d'),'down_type':1}
    inst=institutions(fetch(BASE+'futContractsDateDown',dict(dates,commodityId='TMF'),True))
    if fetch is get:time.sleep(1)
    oi=open_interest(fetch(BASE+'futDataDown',dict(dates,commodity_id='TMF'),True))
    idx=prices(fetch(TWSE,{'date':start.strftime('%Y%m01'),'response':'json'},False))
    keys={k for k in idx if start.isoformat()<=k<=end.isoformat()}
    require(keys and keys==set(inst)==set(oi),'Dates differ across reports '+str(sorted((set(inst)|set(oi)|keys)-(set(inst)&set(oi)&keys))))
    rows={k:[*inst[k],oi[k],idx[k]] for k in keys}
    for k,r in rows.items():valid(k,r)
    return rows
def read():
    out={}
    with DB.open(encoding='utf-8-sig',newline='') as fh:
        for row in csv.DictReader(fh):
            k=row['date']
            require(k not in out,'duplicate '+k)
            out[k]=[int(row[c]) for c in FIELDS[1:5]]+[float(row['taiex'])]
            valid(k,out[k])
    return out
def store(rows):
    require(bool(rows),'empty history')
    csvfile=io.StringIO(newline='');w=csv.writer(csvfile,lineterminator='\n');w.writerow(FIELDS)
    data=[]
    for k,r in sorted(rows.items()):
        valid(k,r)
        w.writerow([k,*r]);data.append([k,*r])
    html=(ROOT/'template.html').read_text(encoding='utf8')
    require(html.count('__TMF_DATA__')==1,'template data slot missing')
    html=html.replace('__TMF_DATA__',json.dumps(data,separators=(',',':'),allow_nan=False))
    for path,content in [(DB,csvfile.getvalue()),(OUT,html)]:
        path.parent.mkdir(exist_ok=True,parents=True)
        tmp=path.with_suffix('.tmp')
        tmp.write_bytes(content.encode('utf8'));os.replace(tmp,path)
    print(len(data),'trading days:',data[0][0],'-',data[-1][0])
def update(rows,start,end,fetch=get):
    require(start<=end,'invalid date range')
    cursor=start; result=dict(rows)
    while cursor<=end:
        stop=min(end,cursor.replace(day=calendar.monthrange(cursor.year,cursor.month)[1]))
        print('TMF',cursor,stop)
        block=month_data(cursor,stop,fetch)
        require(all(k in block for k in rows if str(cursor)<=k<=str(stop)),'remote history incomplete')
        result.update(block);cursor=stop+timedelta(days=1)
        if fetch is get and cursor<=end:time.sleep(1.3)
    return result
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--build-only',action='store_true')
    parser.add_argument('--start',type=date.fromisoformat)
    parser.add_argument('--end',type=date.fromisoformat)
    args=parser.parse_args();rows=read()
    if not args.build_only:
        end=args.end or datetime.now(timezone(timedelta(hours=8))).date()
        start=args.start or date.fromisoformat(max(rows)).replace(day=1)
        rows=update(rows,start,end)
    store(rows)
if __name__=='__main__':main()
