"""A reproducible practice panel with both mature and pending quarters."""

from math import cos, sin

from .dates import signal, window


def dataset() -> dict:
    rows, outcomes = [], []
    for i in range(28):
        cut = signal(2020 + i // 4, 3 * (1 + i % 4))
        end = window(cut)["end"]
        for j in range(8):
            symbol = f"EXAMPLE-{j+1:02}"
            x, y = sin(i + j), cos(i * .8 - j)
            price = round(80 + i + 4*j + 8*x, 2)
            features = dict(mom=x*.1, trend=y*.2, long=.12*x, vol=.25+.1*y, rsi=47+20*x,
                            growth=y*.12, margin=.15+.08*x, capital=.4+.02*y, roa=.02*y,
                            flow=.15+.04*x, liquidity=.25+.05*y, tech_drawdown=-abs(x*.15),
                            fund_cash_trend=y*.13, macro_rate=3+sin(i), text_sentiment=.4*y,
                            lag1=.05*x, lag2=.04*y, lag3=.03*x, lag4=.02*y)
            evidence = [dict(id=k, label=k, value=v, source="practice", period=cut)
                        for k, v in features.items()]
            rows.append(dict(symbol=symbol, cut=cut, end=end, price=price, features=features,
                             evidence=evidence, reason=None))
            if end <= "2026-09-30":
                outcomes.append(dict(symbol=symbol, cut=cut, end=end,
                                     actual=round(price*(1+.17*y-.13*x+.06*sin(i*j)), 2),
                                     available_at=end+"T22:00:00Z"))
    return dict(version=1, name="Fictional quarterly rehearsal", mode="fictional",
                sources=[dict(id="practice", version=1, label="Fictional exercise")],
                rows=rows, outcomes=outcomes)
