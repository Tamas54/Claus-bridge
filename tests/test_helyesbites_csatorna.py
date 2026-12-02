"""12-02 este: a Leutnant a Zoltánnak szóló Signal-üzenet helyett e-mailt írt, és egy oda nem tartozó #17-es helyesbítést
tett bele; a Feldwebel a „Haho”-ra és a „Hello Claus!”-ra is ugyanazt a naptár-pontosítást ismételte. A közös mag
(VÉGREHAJTÁS — a Feldwebel, a Leutnant és a Coordinator örökli) ezt két szabállyal zárja."""
from feldwebel import responder


def test_a_helyesbites_egyszer_es_nem_a_tervezetbe():
    v = responder.VEGREHAJTAS
    assert "helyesbítése: egyszer" in v and "tervezetbe soha" in v


def test_a_megnevezett_csatorna_nem_cserelheto():
    v = responder.VEGREHAJTAS
    assert "megnevezett csatornát ne cseréld le" in v
