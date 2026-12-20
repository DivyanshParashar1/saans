const idle = 5 * 60_000;
const away = 60_000;
const key = "saans.lastActivity";
const hidden = "saans.hiddenAt";

export function expiredSession(now = Date.now()) {
  const last = Number(sessionStorage.getItem(key));
  const left = Number(sessionStorage.getItem(hidden));
  return !!((last && now-last >= idle) || (left && now-left >= away));
}

export function installIdleLock(lock:()=>void) {
  let handle: ReturnType<typeof setTimeout>;
  let ended = false;
  const schedule = () => {
    clearTimeout(handle);
    const remaining = Number(sessionStorage.getItem(key)) + idle - Date.now();
    handle = setTimeout(check, Math.max(0, document.hidden ? Math.min(away,remaining) : remaining));
  };
  function check() {
    if (ended) return;
    if (expiredSession()) {
      ended = true;
      lock();
    } else schedule();
  }
  function activity() {
    if (document.hidden || ended) return;
    if (expiredSession()) return check();
    sessionStorage.setItem(key,String(Date.now()));
    schedule();
  }
  function visibility() {
    if (document.hidden) sessionStorage.setItem(hidden,String(Date.now()));
    check();
    if (!document.hidden) sessionStorage.removeItem(hidden);
  }
  const events = ["pointerdown","keydown","input","wheel","touchstart"];
  sessionStorage.removeItem(hidden);
  sessionStorage.setItem(key,String(Date.now()));
  visibility();
  events.forEach(e=>window.addEventListener(e,activity,true));
  document.addEventListener("visibilitychange",visibility);
  window.addEventListener("pageshow",check);
  return () => {
    ended = true;
    clearTimeout(handle);
    events.forEach(e=>window.removeEventListener(e,activity,true));
    document.removeEventListener("visibilitychange",visibility);
    window.removeEventListener("pageshow",check);
  };
}
