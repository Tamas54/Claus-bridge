"""12-06: a Gmail- és naptárszolgáltatás szálbiztos — minden kérés saját Http-t kap (négy szegmentációs hiba 11-30 óta,
mind a levélfigyelő futása közben, a vermekben googleapiclient → httplib2)."""
from __future__ import annotations

import threading

from google.oauth2.credentials import Credentials

import server


def test_minden_keres_sajat_httpt_kap():
    creds = Credentials(token="hamis-token")
    svc = server.szalbiztos_google("gmail", "v1", creds)
    r1 = svc.users().messages().list(userId="me", q="in:inbox", maxResults=1)
    r2 = svc.users().messages().list(userId="me", q="in:inbox", maxResults=1)
    assert r1.http is not r2.http and r1.http.http is not r2.http.http
    assert r1.http.credentials is creds


def test_szalakbol_egyszerre_kulon_http():
    creds = Credentials(token="hamis-token")
    svc = server.szalbiztos_google("calendar", "v3", creds)
    httpk, zar = [], threading.Lock()

    def _egy():
        r = svc.events().list(calendarId="primary", maxResults=1)
        with zar:
            # 12-16 (Faber #48): az objektum marad a listában, nem csak az id()-je — a szál végén felszabadult Http
            # címét a következő szál újra megkaphatta (a teljes sor alatt 7 == 8), így a közös Http-t sem lehetett
            # megkülönböztetni az újrahasznosított címtől
            httpk.append(r.http.http)
    szalak = [threading.Thread(target=_egy) for _ in range(8)]
    [t.start() for t in szalak]
    [t.join() for t in szalak]
    assert len({id(h) for h in httpk}) == 8
