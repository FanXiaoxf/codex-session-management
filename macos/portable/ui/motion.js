"use strict";

const motionPreference = matchMedia("(prefers-reduced-motion: reduce)");
const mail = document.getElementById("mail");
const puppy = document.getElementById("puppy");
const figure = document.getElementById("figure");
let overMail = false, peeking = false;
let leaveTimer, hideTimer, touchTimer, strokeStart;

function reducedMotion() {
  return prefs.reduce || motionPreference.matches;
}

function artwork(name) {
  return document.getElementById(name).content.firstElementChild.cloneNode(true);
}

mail.append(artwork("letter"));
function playMail(notify) {
  if (reducedMotion() || prefs.quiet || prefs.folded || page !== "panel") return;
  if (notify && document.hidden) return;
  if (!notify && mail.dataset.mail === "alert") return;
  // Re-entering the icon must start a new animation, even with the same name.
  delete mail.dataset.mail;
  void mail.offsetWidth;
  mail.dataset.mail = notify ? "alert" : "hello";
}
mail.addEventListener("animationend", event => {
  if (event.animationName === "mailLift") delete mail.dataset.mail;
});

function animateIn(node) {
  if (reducedMotion()) return;
  if (node.classList.contains("entering")) {
    node.classList.remove("entering");
    void node.offsetWidth;
  }
  node.classList.add("entering");
}

function showPuppy(pose, fresh = false) {
  if (pose === puppy.dataset.pose && !fresh) return;
  clearTimeout(touchTimer);
  delete puppy.dataset.touch;
  strokeStart = null;
  if (pose !== puppy.dataset.pose) send("puppy", {value:pose});
  puppy.hidden = !pose;
  puppy.dataset.pose = pose;
  if (!pose) return figure.replaceChildren();
  figure.replaceChildren(artwork(pose === "letter" ? "letter" : "paws"));
  animateIn(figure);
}

function cancelLeave() {
  clearTimeout(leaveTimer);
  clearTimeout(hideTimer);
  leaveTimer = hideTimer = null;
  puppy.classList.remove("leaving");
}

function syncPuppy(fresh = false) {
  if (layout === "mini" && !prefs.quiet) return showPuppy(peeking ? "peek" : "");
  cancelLeave();
  peeking = false;
  if (layout === "card") return showPuppy("letter", fresh);
  showPuppy(layout === "mini" ? "sleep" : "");
}

function hoverPuppy(inside) {
  if (inside) {
    cancelLeave();
    if (peeking) return;
    peeking = true;
    syncPuppy();
  } else if (peeking && !leaveTimer) {
    // Let the pointer cross the small gaps between paws and capsule.
    leaveTimer = setTimeout(() => {
      puppy.classList.add("leaving");
      hideTimer = setTimeout(() => {
        peeking = false;
        cancelLeave();
        syncPuppy();
      }, reducedMotion() ? 0 : 145);
    }, 250);
  }
}

function react(part) {
  clearTimeout(touchTimer);
  strokeStart = null;
  // A touch takes over the pose. Ending it must not replay the entrance.
  figure.classList.remove("entering");
  delete puppy.dataset.touch;
  void puppy.offsetWidth;
  puppy.dataset.touch = part;
  touchTimer = setTimeout(() => delete puppy.dataset.touch, reducedMotion() ? 520 : 850);
}

function localPoint(x, y) {
  const box = puppy.getBoundingClientRect();
  return {x:128 * (x - box.left) / box.width, y:128 * (y - box.top) / box.height};
}

puppy.onclick = event => {
  if (!event.detail) return react("head");
  const {x,y} = localPoint(event.clientX,event.clientY);
  const side = x < 64 ? "left" : "right";
  const letter = puppy.dataset.pose === "letter";
  if (letter && y >= 62 && (y > 86 || (x > 47 && x < 82))) return react("envelope");
  if (y >= (letter ? 62 : 85)) return react(side + "Paw");
  if (x < 34 || x > 94) return react(side + "Ear");
  if (Math.abs(x - 64) < 19 && y >= (letter ? 37 : 46)) return react("nose");
  react("head");
};

// The non-activating panel also sends coordinates when WebKit lacks focus.
function trackPointer(x, y) {
  const target = document.elementFromPoint(x,y);
  if (layout === "panel") {
    const inside = mail.contains(target);
    if (inside && !overMail) playMail(false);
    overMail = inside;
    return;
  }
  const onPuppy = puppy.contains(target);
  if (layout === "mini" && !prefs.quiet)
    hoverPuppy(onPuppy || document.getElementById("shell").contains(target));
  if (!onPuppy || puppy.dataset.touch) {
    strokeStart = null;
    return;
  }
  const point = localPoint(x,y);
  if (point.y > 44 || point.x < 32 || point.x > 96) {
    strokeStart = null;
    return;
  }
  if (strokeStart === null) strokeStart = point.x;
  if (Math.abs(point.x - strokeStart) >= 20) react("head");
}
document.addEventListener("pointermove", event => {
  if (!event.buttons) trackPointer(event.clientX,event.clientY);
});
document.documentElement.addEventListener("pointerleave", () => trackPointer(-1,-1));
