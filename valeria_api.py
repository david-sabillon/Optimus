"""Adaptador V5: sin reintentos de órdenes; reduceOnly; errores no son ausencia."""
import hashlib
import hmac
import json
import time
from urllib.parse import urlencode, urlsplit
from decimal import Decimal, ROUND_HALF_UP
import requests

HOSTS = {'api-demo.bybit.com'}

class APIError(RuntimeError):
    pass

class ValeriaAPI:
    def __init__(self,p,allow_production=False):
        order,position = urlsplit(p.url),urlsplit(p.url_position)
        if (order.scheme != 'https' or position.scheme != 'https' or order.netloc != position.netloc
            or order.netloc not in HOSTS or order.path != '/v5/order/create' or position.path != '/v5/position/list'
            or order.query or position.query or order.fragment or position.fragment):
            raise APIError('Endpoints V5 no autorizados o inconsistentes')
        if order.netloc == 'api.bybit.com' and not allow_production:
            raise APIError('Producción bloqueada; requiere autorización explícita')
        self.base = f'https://{order.netloc}'
        self.key,self.secret=p.api_key_valeria,p.api_secret_valeria
        if not self.key or not self.secret:
            raise APIError('Credenciales Valeria ausentes')

    def request(self,method,path,params):
        data = urlencode(params) if method=='GET' else json.dumps(params,separators=(',',':'))
        stamp=str(int(time.time()*1000)); window='5000'
        sign=hmac.new(self.secret.encode(),(stamp+self.key+window+data).encode(),hashlib.sha256).hexdigest()
        headers={'X-BAPI-API-KEY':self.key,'X-BAPI-TIMESTAMP':stamp,'X-BAPI-RECV-WINDOW':window,'X-BAPI-SIGN':sign,'Content-Type':'application/json'}
        url=self.base+path
        try:
            r=requests.request(method,url+('?' + data if method=='GET' else ''),headers=headers,
                               data=data if method=='POST' else None,timeout=15,allow_redirects=False)
            if r.status_code != 200: raise APIError(f'HTTP {r.status_code}')
            payload=r.json()
        except (requests.RequestException,ValueError) as e:
            raise APIError('Respuesta API no confirmada') from e
        if payload.get('retCode') != 0 or not isinstance(payload.get('result'),dict):
            raise APIError(f"Bybit rechazó o no confirmó petición: retCode={payload.get('retCode')}")
        return payload['result']

    def position(self,symbol):
        params = {'category': 'linear', 'symbol': symbol}
        rows = []
        seen_cursors = set()
        while True:
            result = self.request('GET', '/v5/position/list', params)
            page = result.get('list')
            cursor = result.get('nextPageCursor', '')
            if not isinstance(page, list) or not isinstance(cursor, str):
                raise APIError('Posición no verificable: respuesta de paginación inválida')
            rows.extend(page)
            if not cursor:
                break
            if cursor in seen_cursors:
                raise APIError('Posición no verificable: cursor repetido')
            seen_cursors.add(cursor)
            params = {**params, 'cursor': cursor}
        if not rows:
            raise APIError('Posición no verificable')
        if any(r.get('symbol') != symbol or int(r.get('positionIdx',-1))!=0 for r in rows):
            raise APIError('Solo modo one-way (positionIdx=0) soportado')
        active=[]
        for r in rows:
            size=Decimal(r['size'])
            if not size.is_finite() or size<0: raise APIError('Tamaño inválido')
            if size>0:
                if r.get('side') not in ('Buy','Sell'): raise APIError('Lado inválido')
                active.append(r)
        if len(active)>1: raise APIError('Posiciones múltiples')
        return active[0] if active else None

    def flat_orders(self,symbol):
        result=self.request('GET','/v5/order/realtime',{'category':'linear','symbol':symbol,'openOnly':0})
        if not isinstance(result.get('list'),list): raise APIError('Órdenes no verificables')
        return not result['list'] and not result.get('nextPageCursor')

    def order(self,symbol,link):
        params={'category':'linear','symbol':symbol,'orderLinkId':link}
        for path in ('/v5/order/realtime','/v5/order/history'):
            result=self.request('GET',path,params)
            rows=result.get('list')
            if not isinstance(rows,list): raise APIError('Estado de orden no verificable')
            rows=[r for r in rows if r.get('orderLinkId')==link and r.get('symbol')==symbol]
            if len(rows)>1: raise APIError('Orden ambigua')
            if rows: return rows[0]
        return None

    def submit(self,symbol,side,qty,link,*,stop=None,take=None,close=False):
        body={'category':'linear','symbol':symbol,'side':side,'orderType':'Market','qty':str(qty),
              'timeInForce':'IOC','positionIdx':0,'orderLinkId':link,'reduceOnly':close}
        if not close:
            if stop is None or take is None: raise ValueError('Falta SL/TP')
            body.update(stopLoss=str(stop),takeProfit=str(take),tpslMode='Full',slTriggerBy='LastPrice',tpTriggerBy='LastPrice')
        result=self.request('POST','/v5/order/create',body)
        if not result.get('orderId'): raise APIError('Orden sin identificador confirmado')
        return result


def instrument_prices(symbol,qty,low,high):
    response=requests.get('https://api.bybit.com/v5/market/instruments-info',params={'category':'linear','symbol':symbol},timeout=15)
    response.raise_for_status(); p=response.json()
    if p.get('retCode')!=0: raise APIError('No se pudo validar instrumento')
    rows=p['result']['list']
    if len(rows)!=1 or rows[0]['symbol']!=symbol: raise APIError('Instrumento no verificable')
    r=rows[0]; lot=r['lotSizeFilter']; q=Decimal(str(qty)); step=Decimal(lot['qtyStep']); tick=Decimal(r['priceFilter']['tickSize'])
    if q<Decimal(lot['minOrderQty']) or q>Decimal(lot.get('maxMktOrderQty',lot['maxOrderQty'])) or q%step:
        raise APIError('Cantidad original no válida según instrumento; no se modifica automáticamente')
    def round_tick(v): return (Decimal(str(v))/tick).to_integral_value(rounding=ROUND_HALF_UP)*tick
    return format(q,'f'), round_tick(low),round_tick(high)
