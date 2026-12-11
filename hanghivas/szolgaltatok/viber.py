"""VIBER — képesség-jelentés és gépi diagnózis; hívást NEM indít, NEM fogad (2026-12-03).

A VALÓS HELYZET (forrásokkal: hanghivas/SZOLGALTATOK.md):
  * Van hivatalos Linux-kliens: a gyártó CDN-je 29.7.0.15-öt ad (deb, AppImage, rpm; 2026-12-01), a Flathub
    `com.viber.Viber` ugyanezt a .deb-et csomagolja. Hívni tud (hang, videó), de csak a telefonon regisztrált fiók
    párjaként, és a Viber maga írja: „Regular updates and support are limited for Linux”.
  * Hívásra NINCS nyilvános API: a REST bot API csak üzenetet küld (szöveg, kép, fájl, …), hívás-eseménye sincs.
  * Ami marad, az az asztali kliens gépi kezelése (AT-SPI vagy képernyő) + a hang PipeWire-folyamként. Ezt a Viber
    felhasználási feltételeinek 7. pontja tiltja („use any robot … or other automated means or interface to access the
    Services”), Waylanden a gépi bemenet csak a RemoteDesktop-portálon át, felhasználói engedéllyel megy, és a
    kapcsolódást a képernyőről kellene kitalálni (nincs protokoll-esemény). Ezért itt nincs megvalósítás: minden
    hívásművelet `NemTamogatott`, az okkal.

A `diagnozis()` csak lekérdez: fájlok megléte, `flatpak info`, `snap list`, `busctl --auto-start=no` (a D-Bus nem
indít el semmit), `pgrep`, `loginctl`. Programot nem indít, hálózatra nem megy, minden külső parancs rövid
időkorláttal fut, és ami hiányzik, az egy „nem rendben” sor, nem kivétel.

A közös asztali ellenőrzések (`futtat`, `munkamenet_sor`, `atspi_sor`, `pipewire_sor`) itt élnek, a WhatsApp is ezeket
használja; ha lesz harmadik asztali szolgáltató, külön modulba költöznek.
"""
from __future__ import annotations

import asyncio
import glob
import os
import shutil
import subprocess
from pathlib import Path

from hanghivas.szolgaltato import Diagnozis, Kepessegek, Szolgaltato

#: egy külső lekérdező parancs leghosszabb futása (másodperc)
PARANCS_IDOKORLAT_S = 3.0


# --------------------------------------------------------------------------------------------------------------------
# Közös, mellékhatás nélküli gépi ellenőrzések (Viber és WhatsApp)
# --------------------------------------------------------------------------------------------------------------------

def futtat(parancs: list[str], idokorlat: float = PARANCS_IDOKORLAT_S) -> tuple[int | None, str, str]:
    """Egy lekérdező parancs futtatása időkorláttal. → (kilépési kód, stdout, hiba szövege). Soha nem dob:
    a hiányzó program, az időtúllépés és az OS-hiba a harmadik elemben jön vissza, a kód ekkor None."""
    kornyezet = dict(os.environ, LC_ALL="C", LANG="C")
    try:
        kesz = subprocess.run(parancs, capture_output=True, text=True, timeout=idokorlat, env=kornyezet,
                              stdin=subprocess.DEVNULL, check=False)
    except FileNotFoundError:
        return None, "", f"a(z) `{parancs[0]}` nincs a gépen"
    except subprocess.TimeoutExpired:
        return None, "", f"időtúllépés ({idokorlat:g} s): {parancs[0]}"
    except (OSError, ValueError) as e:
        return None, "", f"{parancs[0]}: {type(e).__name__}: {e}"
    return kesz.returncode, (kesz.stdout or "").strip(), (kesz.stderr or "").strip()


def _futasi_konyvtar() -> Path:
    return Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")


def munkamenet_sor(diag: Diagnozis) -> None:
    """Wayland vagy X11? Előbb a környezet, aztán a futási könyvtár socketjei, végül a loginctl (csak olvas)."""
    tipus, honnan = (os.environ.get("XDG_SESSION_TYPE") or "").strip().lower(), "XDG_SESSION_TYPE"
    if tipus not in ("wayland", "x11"):
        wl = os.environ.get("WAYLAND_DISPLAY") or "wayland-0"
        wl_ut = Path(wl) if wl.startswith("/") else _futasi_konyvtar() / wl
        if wl_ut.exists():
            tipus, honnan = "wayland", f"socket: {wl_ut}"
        else:
            sid = os.environ.get("XDG_SESSION_ID") or "auto"
            kod, ki, _ = futtat(["loginctl", "show-session", sid, "-p", "Type", "--value"])
            if kod == 0 and ki.strip().lower() in ("wayland", "x11"):
                tipus, honnan = ki.strip().lower(), "loginctl"
            elif os.environ.get("DISPLAY"):
                tipus, honnan = "x11", "DISPLAY"
            else:
                tipus = ""
    xwayland = os.environ.get("DISPLAY") or ""
    if tipus == "wayland":
        diag.ad("grafikus munkamenet", True,
                f"wayland ({honnan}); XWayland: {'DISPLAY=' + xwayland if xwayland else 'nincs DISPLAY'} — gépi "
                "bemenet Waylanden csak a RemoteDesktop-portálon át, felhasználói engedéllyel; az xdotool-féle "
                "eszközök csak XWayland-ablakon hatnak")
    elif tipus == "x11":
        diag.ad("grafikus munkamenet", True, f"x11 ({honnan})")
    else:
        diag.ad("grafikus munkamenet", False, "nem állapítható meg (nincs XDG_SESSION_TYPE, Wayland-socket, "
                                              "loginctl-válasz és DISPLAY) — fej nélküli környezet?")


def atspi_sor(diag: Diagnozis) -> None:
    """Az AT-SPI akadálymentességi busz: fut-e, és be van-e kapcsolva. `--auto-start=no`: nem indít el semmit."""
    allas: dict[str, str] = {}
    hiba = ""
    for tul in ("IsEnabled", "ScreenReaderEnabled"):
        kod, ki, err = futtat(["busctl", "--user", "--auto-start=no", "get-property", "org.a11y.Bus",
                               "/org/a11y/bus", "org.a11y.Status", tul])
        if kod == 0 and ki.startswith("b "):
            allas[tul] = ki[2:].strip()
        else:
            hiba = err or ki or f"busctl kilépési kód: {kod}"
            break
    if len(allas) == 2:
        bekapcsolva = "true" in allas.values() or os.environ.get("QT_LINUX_ACCESSIBILITY_ALWAYS_ON") == "1"
        diag.ad("AT-SPI busz (org.a11y.Bus)", True,
                f"fut; IsEnabled={allas['IsEnabled']}, ScreenReaderEnabled={allas['ScreenReaderEnabled']}"
                + ("" if bekapcsolva else " — a Qt-alkalmazás (pl. a Viber) így nem ad akadálymentességi fát; "
                                          "ehhez IsEnabled=true vagy QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1 kell"))
        return
    if "nincs a gépen" in hiba:          # busctl nélkül: a gdbus-szal csak a név tulajdonosát kérdezzük
        kod, ki, err = futtat(["gdbus", "call", "--session", "--dest", "org.freedesktop.DBus", "--object-path",
                               "/org/freedesktop/DBus", "--method", "org.freedesktop.DBus.NameHasOwner",
                               "org.a11y.Bus"])
        if kod == 0:
            fut = "true" in ki
            diag.ad("AT-SPI busz (org.a11y.Bus)", fut, "fut (gdbus)" if fut else "nem fut (gdbus: nincs tulajdonos)")
            return
        hiba = f"{hiba}; gdbus: {err or ki or kod}"
    diag.ad("AT-SPI busz (org.a11y.Bus)", False, f"nem érhető el — {hiba}")


def pipewire_sor(diag: Diagnozis) -> None:
    """Fut-e a PipeWire (és a pipewire-pulse, amin át a PulseAudio-kliensek — pl. a Viber — hangot adnak)."""
    socket_ = _futasi_konyvtar() / "pipewire-0"
    uid = str(os.getuid())
    folyamatok, hibak = [], []
    for nev in ("pipewire", "pipewire-pulse", "wireplumber"):
        kod, _, err = futtat(["pgrep", "-u", uid, "-x", nev])
        if kod == 0:
            folyamatok.append(nev)
        elif kod is None:
            hibak.append(err)
    rendben = socket_.exists() and "pipewire" in folyamatok and "pipewire-pulse" in folyamatok
    reszlet = (f"socket {'megvan' if socket_.exists() else 'NINCS'} ({socket_}); fut: "
               f"{', '.join(folyamatok) or 'semmi'}")
    if hibak:
        reszlet += f"; {'; '.join(dict.fromkeys(hibak))}"
    diag.ad("PipeWire hangkiszolgáló", rendben, reszlet)


# --------------------------------------------------------------------------------------------------------------------
# Viber
# --------------------------------------------------------------------------------------------------------------------

FLATPAK_ID = "com.viber.Viber"
DEB_PROGRAM = Path("/opt/viber/Viber")                  # a gyártói .deb ide telepít (a Flathub is innen bontja ki)
DEB_DPKG_LISTA = Path("/var/lib/dpkg/info/viber.list")
PROFIL_KONYVTAR = Path.home() / ".ViberPC"              # az első indításkor jön létre
DESKTOP_KONYVTARAK = (
    "/usr/share/applications", "/usr/local/share/applications", "~/.local/share/applications",
    "/var/lib/flatpak/exports/share/applications", "~/.local/share/flatpak/exports/share/applications",
    "/var/lib/snapd/desktop/applications",
)
APPIMAGE_KONYVTARAK = ("~/Applications", "~/Downloads", "~/Letöltések", "~/.local/bin", "~/bin", "/opt")


def _verzio_sor(szoveg: str, kulcs: str) -> str:
    for sor in szoveg.splitlines():
        if sor.strip().lower().startswith(kulcs.lower()):
            return sor.split(":", 1)[-1].strip()
    return ""


class ViberSzolgaltato(Szolgaltato):
    nev = "viber"
    hiany_oka = ("a Viber hívásra nem ad nyilvános API-t (a REST bot API csak üzenetet küld), az asztali kliens gépi "
                 "kezelését pedig a felhasználási feltételei tiltják (7. pont: „robot … vagy más automatizált "
                 "eszköz”) — ezért ez a szolgáltató csak jelent, hívást nem kezel (hanghivas/SZOLGALTATOK.md)")

    async def kepessegek(self) -> Kepessegek:
        return Kepessegek(
            nev=self.nev, kimeno=False, bejovo=False, letetel=False, allapot_esemeny=False, kontakt_feloldas=False,
            hang=None, kiserleti=False,
            megjegyzes="Blokkoló: hívásra nincs hivatalos API, csak az asztali kliens gépi kezelése maradna, amit a "
                       "Viber feltételei tiltanak, és a kapcsolódást protokoll-esemény helyett a képernyőről kellene "
                       "kitalálni.")

    async def diagnozis(self) -> Diagnozis:
        return await asyncio.to_thread(self._diagnozis)

    # ---- szinkron rész (külön szálon, hogy az eseményhurok ne álljon) ----

    def _diagnozis(self) -> Diagnozis:
        diag = Diagnozis(self.nev)
        diag.ad("hivatalos hívás-API", False, "nincs: a Viber REST bot API üzenetet küld, hívást nem "
                                              "(developers.viber.com/docs/api/rest-bot-api)")
        self._kliens_sor(diag)
        diag.ad("Viber-profil a gépen (~/.ViberPC)", PROFIL_KONYVTAR.is_dir(),
                "megvan — a kliens futott már; a telefonos fiókkal való összekötést ez nem igazolja"
                if PROFIL_KONYVTAR.is_dir() else
                "nincs — a kliens még nem futott; a Viber asztalon csak a telefonon regisztrált fiók párjaként megy")
        munkamenet_sor(diag)
        atspi_sor(diag)
        pipewire_sor(diag)
        return diag

    def _kliens_sor(self, diag: Diagnozis) -> None:
        talalat: list[str] = []
        reszek: list[str] = []

        # 1. gyártói .deb
        if DEB_PROGRAM.exists():
            talalat.append(f"deb ({DEB_PROGRAM})")
            reszek.append("deb: megvan" + (" (dpkg-ban nyilvántartva)" if DEB_DPKG_LISTA.exists() else ""))
        else:
            reszek.append("deb: nincs")

        # 2. Flathub
        kod, ki, err = futtat(["flatpak", "info", FLATPAK_ID])
        if kod == 0:
            v = _verzio_sor(ki, "Version")
            talalat.append(f"flatpak {FLATPAK_ID}" + (f" {v}" if v else ""))
            reszek.append(f"flatpak: megvan{(' ' + v) if v else ''}")
        else:
            reszek.append(f"flatpak: {'nincs' if kod is not None else err}")

        # 3. Snap Store
        kod, ki, err = futtat(["snap", "list", "viber"])
        if kod == 0:
            sorok = ki.splitlines()
            v = sorok[1].split()[1] if len(sorok) > 1 and len(sorok[1].split()) > 1 else ""
            talalat.append("snap viber" + (f" {v}" if v else ""))
            reszek.append(f"snap: megvan{(' ' + v) if v else ''}")
        else:
            reszek.append(f"snap: {'nincs' if kod is not None else err}")

        # 4. AppImage a szokásos helyeken
        appimage = [p for d in APPIMAGE_KONYVTARAK for p in glob.glob(os.path.join(os.path.expanduser(d), "*"))
                    if p.lower().endswith(".appimage") and "viber" in os.path.basename(p).lower()]
        if appimage:
            talalat.append(f"AppImage ({appimage[0]})")
        reszek.append(f"AppImage: {'megvan' if appimage else 'nincs'}")

        # 5. .desktop-fájl
        desktop = [p for d in DESKTOP_KONYVTARAK for p in glob.glob(os.path.join(os.path.expanduser(d), "*.desktop"))
                   if "viber" in os.path.basename(p).lower()]
        reszek.append(f".desktop: {os.path.basename(desktop[0]) if desktop else 'nincs'}")

        # 6. PATH
        utvonal = shutil.which("viber") or shutil.which("Viber")
        if utvonal:
            talalat.append(f"PATH ({utvonal})")
        reszek.append(f"PATH: {utvonal or 'nincs'}")

        diag.ad("Viber asztali kliens", bool(talalat),
                ("telepítve: " + ", ".join(talalat) if talalat else
                 "csak .desktop-fájl van, futtatható nincs" if desktop else "nincs telepítve")
                + " — " + " · ".join(reszek))
