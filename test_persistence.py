import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from persistence_strategy import *
from valeria_api import ValeriaAPI, APIError


def bars(returns, start=0):
    from math import exp
    out=[]; c=100.
    for i,r in enumerate([0]+returns):
        o=c;c*=exp(r);out.append(Candle(start+i*HOUR,o,max(o,c)+.01,min(o,c)-.01,c))
    return out

class Rules(unittest.TestCase):
    def test_buy(self):
        r=bars([.001,-.001]*300+[.004]*13);b=r[-1].ts+HOUR
        s=signal(r,b);self.assertEqual(s.side,'Buy');self.assertEqual(s.reversals,0)
        self.assertAlmostEqual(s.persistence,1)
    def test_sell(self):
        r=bars([.001,-.001]*300+[-.004]*13);self.assertEqual(signal(r,r[-1].ts+HOUR).side,'Sell')
    def test_chop(self):
        r=bars([.001,-.001]*300+[.004,-.004]*7);self.assertIsNone(signal(r,r[-1].ts+HOUR).side)
    def test_reversal_boundary(self):
        base=[.001,-.001]*300
        r=bars(base+[-.004]+[.004]*4+[-.004]*2+[.004]*6)
        s=signal(r,r[-1].ts+HOUR);self.assertEqual(s.reversals,3);self.assertEqual(s.side,'Buy')
        r=bars(base+[.004]+[-.004]+[.004]*4+[-.004]+[.004]*6)
        s=signal(r,r[-1].ts+HOUR);self.assertEqual(s.reversals,4);self.assertIsNone(s.side)
    def test_no_future(self):
        r=bars([.001,-.001]*300+[.004]*13);b=r[-1].ts+HOUR
        self.assertEqual(signal(r,b),signal(r+[Candle(b,100,10000,1,1)],b))
    def test_low_travel(self):
        r=bars([.004,-.004]*300+[.001]*13);self.assertIsNone(signal(r,r[-1].ts+HOUR).side)
    def test_stale(self):
        r=bars([.001]*600);self.assertIsNone(signal(r,r[-1].ts+2*HOUR))
    def test_time_qty(self):
        self.assertFalse(timed_exit(24*HOUR-1,0));self.assertTrue(timed_exit(24*HOUR,0));self.assertEqual(quantity(10),4);self.assertEqual(quantity(.1),.04)
    def test_demo_only(self):
        p=SimpleNamespace(url='https://api.bybit.com/v5/order/create',url_position='https://api.bybit.com/v5/position/list',api_key_valeria='fake',api_secret_valeria='fake')
        with self.assertRaises(APIError):ValeriaAPI(p,True)
    def test_reduce_only(self):
        p=SimpleNamespace(url='https://api-demo.bybit.com/v5/order/create',url_position='https://api-demo.bybit.com/v5/position/list',api_key_valeria='fake',api_secret_valeria='fake')
        api=ValeriaAPI(p)
        with patch.object(api,'request',return_value={'orderId':'id'}) as req:
            api.submit('BTCUSDT','Sell','1','test',close=True)
            self.assertTrue(req.call_args.args[2]['reduceOnly'])
            self.assertNotIn('stopLoss',req.call_args.args[2])


class PositionPagination(unittest.TestCase):
    def setUp(self):
        self.api = ValeriaAPI(SimpleNamespace(
            url='https://api-demo.bybit.com/v5/order/create',
            url_position='https://api-demo.bybit.com/v5/position/list',
            api_key_valeria='fake',
            api_secret_valeria='fake',
        ))
        self.flat = {'symbol': 'BTCUSDT', 'positionIdx': 0, 'size': '0', 'side': ''}

    def test_paginated_flat_position(self):
        pages = [
            {'list': [self.flat], 'nextPageCursor': 'next'},
            {'list': [self.flat], 'nextPageCursor': ''},
        ]
        with patch.object(self.api, 'request', side_effect=pages) as request:
            self.assertIsNone(self.api.position('BTCUSDT'))
        self.assertEqual(request.call_count, 2)
        self.assertEqual(request.call_args.args[2], {
            'category': 'linear', 'symbol': 'BTCUSDT', 'cursor': 'next',
        })

    def test_active_position_on_second_page(self):
        active = {**self.flat, 'size': '1', 'side': 'Buy'}
        pages = [
            {'list': [self.flat], 'nextPageCursor': 'next'},
            {'list': [active], 'nextPageCursor': ''},
        ]
        with patch.object(self.api, 'request', side_effect=pages):
            self.assertEqual(self.api.position('BTCUSDT'), active)

    def test_repeated_cursor_blocks_position(self):
        page = {'list': [self.flat], 'nextPageCursor': 'next'}
        with patch.object(self.api, 'request', side_effect=[page, page]):
            with self.assertRaisesRegex(APIError, 'cursor repetido'):
                self.api.position('BTCUSDT')


class Lifecycle(unittest.TestCase):
    def test_journal_restart_no_duplicate(self):
        from main import Journal
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'state.db';j=Journal(path)
            self.assertTrue(j.entry('a','BTC',0,'Buy','1','link'))
            j.close();j=Journal(path)
            self.assertFalse(j.entry('a','BTC',4*HOUR,'Buy','1','link2'))
            row=j.current('a','BTC');j.update(row,'active');row=j.current('a','BTC')
            j.update(row,'done',boundary=24*HOUR)
            self.assertTrue(j.claimed('a','BTC',24*HOUR));self.assertFalse(j.entry('a','BTC',24*HOUR,'Buy','1','link3'))
            self.assertTrue(j.entry('a','BTC',28*HOUR,'Buy','1','link4'));j.close()
    def test_unknown_order_blocks(self):
        from main import Journal,reconcile
        with tempfile.TemporaryDirectory() as d:
            j=Journal(Path(d)/'state.db');j.entry('a','BTC',0,'Buy','1','link')
            api=SimpleNamespace(order=lambda *args:None)
            self.assertTrue(reconcile(api,j,'a','BTC',None,4*HOUR))
            self.assertEqual(j.current('a','BTC')['phase'],'entry_pending');j.close()
    def test_unknown_position_blocked(self):
        from main import Journal,reconcile
        with tempfile.TemporaryDirectory() as d:
            j=Journal(Path(d)/'state.db')
            with self.assertRaises(RuntimeError):reconcile(None,j,'a','BTC',{'side':'Buy','size':'1'},0)
            j.close()

if __name__=='__main__':unittest.main()
