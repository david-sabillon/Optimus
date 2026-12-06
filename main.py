"""Optimus: persistence hold24, Valeria DEMO only. Default: observe."""
import argparse
import csv
import fcntl
import hashlib
import logging
import sqlite3
import time
from pathlib import Path
from datetime import datetime, timezone
from decimal import Decimal
import requests
from parameters_file import get_parameters, get_global_parameters
from persistence_strategy import (HOUR, FOUR, DAY, candles, signal, timed_exit,
                                  quantity, thresholds)
from valeria_api import ValeriaAPI, instrument_prices

ROOT=Path(__file__).resolve().parent
SYMBOLS='BTCUSDT TSLAUSDT TSMUSDT INTCUSDT HOODUSDT METAUSDT GOOGLUSDT AMZNUSDT SNDKUSDT AAPLUSDT PLTRUSDT MSTRUSDT COINUSDT NVDAUSDT CSCOUSDT ORCLUSDT EWYUSDT BABAUSDT SPYUSDT SOXLUSDT SPCXUSDT NOKIAUSDT HYUNDAIUSDT XAUUSDT CLUSDT NFLXUSDT ANTUSDT'.split()
LOG=logging.getLogger('persistence')
DELAY=70
WINDOW=900
TERMINAL={'Filled','Cancelled','Rejected','PartiallyFilledCanceled','Deactivated'}


def now_ms(): return int(time.time()*1000)
def boundary_now():
    n=now_ms(); return n-n%HOUR

def in_window(boundary): return DELAY <= (now_ms()-boundary)/1000 < WINDOW


def market(symbol, interval, limit):
    for attempt in range(3):
        try:
            r=requests.get('https://api.bybit.com/v5/market/kline',params={'category':'linear','symbol':symbol,'interval':interval,'limit':limit},timeout=12,allow_redirects=False)
            r.raise_for_status(); p=r.json()
            if p.get('retCode')!=0 or p['result']['symbol']!=symbol: raise ValueError('Kline no confirmada')
            return candles(p['result']['list'])
        except (requests.RequestException,ValueError,KeyError):
            if attempt==2: raise RuntimeError('No se pudo obtener OHLC') from None
            time.sleep(1+attempt)


def notify(p,message):
    if not p.tg_bot_token or not p.tg_chat_id: return
    try:
        r=requests.post(f'https://api.telegram.org/bot{p.tg_bot_token}/sendMessage',data={'chat_id':p.tg_chat_id,'text':message},timeout=5,allow_redirects=False)
        if r.status_code!=200: LOG.warning('Telegram no confirmado')
    except requests.RequestException: LOG.warning('Telegram no confirmado')


def event(symbol,boundary,event_type,**fields):
    # Append only; no secrets. Separate observations from demo execution.
    path=ROOT/'persistence_events.csv'
    keys=['utc','symbol','boundary_utc','event','mode','side','persistence','reversals','relative','qty','reference','sl','tp','link','detail']
    with path.open('a',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=keys)
        if f.tell()==0:w.writeheader()
        w.writerow(dict(utc=datetime.now(timezone.utc).isoformat(),symbol=symbol,boundary_utc=datetime.fromtimestamp(boundary/1000,timezone.utc).isoformat(),event=event_type,**fields))


class Journal:
    """Lifecycle persisted before each POST. Never resubmit an unknown order.
    One entry per symbol per decision; active positions survive restarts.
    """
    def __init__(self,path):
        self.db=sqlite3.connect(path)
        self.db.row_factory=sqlite3.Row
        self.db.execute('CREATE TABLE IF NOT EXISTS trades(account TEXT,symbol TEXT,entry_boundary INTEGER,side TEXT,qty TEXT,entry_link TEXT,phase TEXT,close_link TEXT,close_boundary INTEGER,PRIMARY KEY(account,symbol,entry_boundary))')
        self.db.commit()
    def current(self,a,s):
        return self.db.execute("SELECT * FROM trades WHERE account=? AND symbol=? AND phase!='done' ORDER BY entry_boundary DESC LIMIT 1",(a,s)).fetchone()
    def claimed(self,a,s,b):
        return self.db.execute('SELECT 1 FROM trades WHERE account=? AND symbol=? AND (entry_boundary=? OR close_boundary=?)',(a,s,b,b)).fetchone() is not None
    def entry(self,a,s,b,side,qty,link):
        if self.current(a,s) or self.claimed(a,s,b): return False
        self.db.execute('INSERT INTO trades VALUES (?,?,?,?,?,?,?,NULL,NULL)',(a,s,b,side,str(qty),link,'entry_pending'));self.db.commit();return True
    def update(self,row,phase,link=None,boundary=None):
        if link is not None:
            self.db.execute('UPDATE trades SET phase=?,close_link=?,close_boundary=? WHERE account=? AND symbol=? AND entry_boundary=?',(phase,link,boundary,row['account'],row['symbol'],row['entry_boundary']))
        elif boundary is not None:
            self.db.execute('UPDATE trades SET phase=?,close_boundary=? WHERE account=? AND symbol=? AND entry_boundary=?',(phase,boundary,row['account'],row['symbol'],row['entry_boundary']))
        else:
            self.db.execute('UPDATE trades SET phase=? WHERE account=? AND symbol=? AND entry_boundary=?',(phase,row['account'],row['symbol'],row['entry_boundary']))
        self.db.commit()
    def close(self): self.db.close()


def link_id(a,s,b,action):return 'opp24-'+hashlib.sha256(f'{a}|{s}|{b}|{action}'.encode()).hexdigest()[:29]


def reconcile(api,journal,a,s,pos,b):
    """Returns True if symbol is occupied or action is blocked this cycle."""
    row=journal.current(a,s)
    if row is None:
        if pos: raise RuntimeError('Posición ajena a esta rama: cerrar/reconciliar manualmente')
        return False
    phase=row['phase']
    if phase in ('entry_pending','close_pending'):
        link=row['entry_link'] if phase=='entry_pending' else row['close_link']
        order=api.order(s,link)
        if not order or order.get('orderStatus') not in TERMINAL:
            LOG.warning('%s orden pendiente o desconocida; no se reenvía (%s)',s,link)
            return True
        filled=Decimal(str(order.get('cumExecQty','0')))
        if phase=='entry_pending':
            if pos and filled>0 and pos['side']==row['side'] and Decimal(pos['size'])<=filled:
                journal.update(row,'active')
            elif not pos:
                journal.update(row,'done',boundary=b);return True
            else: raise RuntimeError('Posición no coincide con entrada registrada')
        else:
            if not pos: journal.update(row,'done',boundary=b);return True
            # Previous close is terminal; remaining quantity may be retried next hour.
            journal.update(row,'active')
            if row['close_boundary']==b:return True
        row=journal.current(a,s)
    if not pos:
        journal.update(row,'done',boundary=b);return True
    if pos['side']!=row['side'] or Decimal(pos['size'])>Decimal(row['qty']):
        raise RuntimeError('Posición modificada fuera del bot; gestión manual necesaria')
    if not pos.get('stopLoss') or not pos.get('takeProfit') or Decimal(pos['stopLoss'])<=0 or Decimal(pos['takeProfit'])<=0:
        LOG.error('%s posición sin SL/TP confirmado; revisar DEMO',s)
    return True


def evaluate(symbol,b,execute,journal):
    g=get_global_parameters();p=get_parameters(symbol)
    if p.symbol!=symbol:raise ValueError('Símbolo de JSON no coincide')
    if g.system_on is not True:return
    enabled=p.status==1 and g.trend_market is True
    mode='DEMO' if execute else 'OBSERVE'
    api=ValeriaAPI(p) if execute else None
    a=hashlib.sha256((api.base+'|'+api.key).encode()).hexdigest() if api else None
    if api:
        pos=api.position(symbol)
        occupied=reconcile(api,journal,a,symbol,pos,b)
        if occupied:
            row=journal.current(a,symbol)
            if pos and row and row['phase']=='active' and timed_exit(b,row['entry_boundary']) and row['close_boundary']!=b:
                if get_global_parameters().system_on is not True:return
                if not in_window(b):return
                side='Sell' if pos['side']=='Buy' else 'Buy';link=link_id(a,symbol,b,'close')
                journal.update(row,'close_pending',link,b)
                result=api.submit(symbol,side,pos['size'],link,close=True)
                event(symbol,b,'close_ack',mode=mode,side=side,qty=pos['size'],link=link,detail='time24; fill pending')
                notify(p,f'{symbol} Valeria persist24: solicitud cierre 24h aceptada; fill pendiente')
            return
        if journal.claimed(a,symbol,b):return
    if not enabled or b%FOUR or not in_window(b):return
    hours=market(symbol,'60',700)
    sig=signal(hours,b)
    if sig is None:return
    # Same common warmup as phase2 (20 closed candles each); no HA calculation.
    four=[r for r in market(symbol,'240',25) if r.ts+FOUR<=b]
    days=[r for r in market(symbol,'D',25) if r.ts+DAY<=b]
    if len(four)<20 or len(days)<20 or four[-1].ts!=b-FOUR:return
    fields=dict(mode=mode,side=sig.side or 'NEUTRAL',persistence=sig.persistence,reversals=sig.reversals,relative=sig.relative)
    event(symbol,b,'signal',**fields)
    if not sig.side:return
    qty=quantity(p.qty)
    # Preserve research parameters; no silent changes from global settings.
    if float(g.max_threshold)!=150:raise ValueError('hold24 requiere max_threshold=150; no se cambia automáticamente')
    lo,hi=thresholds(four[-1].c,qty,150)
    cur=next((r for r in hours if r.ts==b),None)
    if cur is None or not 0<lo<cur.o<hi or not lo<cur.c<hi:return
    if not execute:return
    if not api.flat_orders(symbol):raise RuntimeError('Órdenes activas; entrada bloqueada')
    qty,lo,hi=instrument_prices(symbol,qty,lo,hi)
    if not 0<float(lo)<cur.c<float(hi):return
    latest=get_global_parameters();lp=get_parameters(symbol)
    if latest.system_on is not True or latest.trend_market is not True or lp.status!=1 or latest.max_threshold!=g.max_threshold:return
    if any(getattr(lp,k)!=getattr(p,k) for k in ('qty','url','url_position','api_key_valeria','api_secret_valeria')):return
    if not in_window(b) or api.position(symbol) is not None or not api.flat_orders(symbol):return
    link=link_id(a,symbol,b,'entry')
    if not journal.entry(a,symbol,b,sig.side,qty,link):return
    sl,tp=(lo,hi) if sig.side=='Buy' else (hi,lo)
    result=api.submit(symbol,sig.side,qty,link,stop=sl,take=tp)
    event(symbol,b,'entry_ack',**fields,qty=qty,reference=four[-1].c,sl=sl,tp=tp,link=link,detail='fill pending')
    notify(p,f'{symbol} Valeria persist24: solicitud {sig.side} aceptada; fill pendiente')


def run(symbols,execute=False,once=False):
    logging.Formatter.converter=time.gmtime
    logging.basicConfig(level=logging.INFO,format='%(asctime)sZ %(levelname)s %(message)s',handlers=[logging.StreamHandler(),logging.FileHandler(ROOT/'persistence_activity.log',encoding='utf-8')])
    LOG.info('Optimus persist24 | %s', 'DEMO' if execute else 'OBSERVACIÓN')
    with (ROOT/'.persistence.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        journal=Journal(ROOT/'persistence_orders.sqlite3') if execute else None
        try:
            processed=None
            while True:
                b=boundary_now()
                if in_window(b) and b!=processed:
                    processed=b
                    for symbol in symbols:
                        if not in_window(b):LOG.warning('Fin de ventana; símbolos restantes omitidos');break
                        try:evaluate(symbol,b,execute,journal)
                        except Exception as exc:LOG.error('%s omitido: %s (%s)',symbol,type(exc).__name__,str(exc) if isinstance(exc,(ValueError,RuntimeError)) else 'verificar API/datos')
                    if once:return
                elif once:LOG.info('Fuera de ventana UTC (+70s a +15min)');return
                time.sleep(2)
        finally:
            if journal:journal.close()

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute',action='store_true',help='Enviar órdenes exclusivamente a api-demo.bybit.com')
    parser.add_argument('--once',action='store_true')
    parser.add_argument('--symbols',nargs='+',choices=SYMBOLS,default=SYMBOLS)
    args=parser.parse_args();run(args.symbols,args.execute,args.once)
