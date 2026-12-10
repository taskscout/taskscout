for (const conversation of document.querySelectorAll(".example-conversation")) {
  // Match the breakpoint that removes the phone frame in docs.css.
  const frameless = matchMedia("(max-width: 767px)");
  const chart = conversation.querySelector(".example-chart");
  function updateChartAvailability() {
    chart.disabled = frameless.matches;
  }
  updateChartAvailability();
  frameless.addEventListener("change", updateChartAvailability);

  conversation.addEventListener("click", (event) => {
    const trigger = event.target.closest(".example-zoom-trigger");
    if (!trigger || trigger.disabled || document.querySelector(".example-zoom")) return;

    const viewportZoom = trigger === chart;
    const thumbnail = trigger.querySelector("img");
    const caption = trigger.dataset.caption;
    const overlay = document.createElement("div");
    const figure = document.createElement("figure");
    const image = document.createElement("img");
    const listeners = new AbortController();
    const options = { capture: true, signal: listeners.signal };
    const viewport = window.visualViewport;
    const duration = matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 180;

    overlay.className = "example-zoom";
    if (viewportZoom) overlay.classList.add("example-zoom-viewport");
    overlay.tabIndex = -1;
    overlay.setAttribute("role", "dialog");
    overlay.setAttribute("aria-modal", "true");
    overlay.setAttribute("aria-label", caption || "Home task burndown chart");
    image.src = trigger.dataset.zoomSrc || thumbnail.currentSrc || thumbnail.src;
    image.alt = trigger.dataset.zoomAlt || thumbnail.alt;
    let artwork = image;
    if (trigger.dataset.zoomSrc) {
      artwork = document.createElement("div");
      artwork.className = "example-zoom-crop";
      const crop = document.createElement("div");
      crop.append(image);
      artwork.append(crop);
    }
    figure.append(artwork);
    if (caption) {
      const label = document.createElement("figcaption");
      label.textContent = caption;
      figure.append(label);
    }
    overlay.append(figure);
    const zoomContainer = viewportZoom ? document.body : conversation;
    zoomContainer.append(overlay);

    function placeImage() {
      const screen = overlay.getBoundingClientRect();
      const viewLeft = viewport?.offsetLeft ?? 0;
      const viewTop = viewport?.offsetTop ?? 0;
      const left = Math.max(screen.left, viewLeft);
      const top = Math.max(screen.top, viewTop);
      const right = Math.min(screen.right, viewLeft + (viewport?.width ?? innerWidth));
      const bottom = Math.min(screen.bottom, viewTop + (viewport?.height ?? innerHeight));
      if (right <= left || bottom <= top) return;

      const gutter = 12;
      const labelHeight = caption ? figure.lastElementChild.getBoundingClientRect().height + 4 : 0;
      const aspectRatio = (thumbnail.naturalWidth / thumbnail.naturalHeight) || 1;
      const width = Math.max(1, Math.min(
        (right - left) - 2 * gutter,
        ((bottom - top) - 2 * gutter - labelHeight) * aspectRatio,
        caption ? 240 : Infinity,
      ));
      const height = width / aspectRatio;
      artwork.style.width = width + "px";
      artwork.style.height = height + "px";
      if (caption) artwork.style.setProperty("--example-portrait-size", width + "px");
      figure.style.left = ((left + right - width) / 2 - screen.left) + "px";
      figure.style.top = ((top + bottom - height - labelHeight) / 2 - screen.top) + "px";
    }

    function thumbnailTransform() {
      const source = thumbnail.getBoundingClientRect();
      const target = artwork.getBoundingClientRect();
      return `translate(${source.left - target.left}px, ${source.top - target.top}px)
        scale(${source.width / target.width}, ${source.height / target.height})`;
    }

    placeImage();
    overlay.focus({ preventScroll: true });
    const openingZoom = figure.animate(
      [{ transform: thumbnailTransform() }, { transform: "none" }],
      { duration, easing: "ease-out" },
    );
    const openingFade = overlay.animate([{ opacity: 0 }, { opacity: 1 }], { duration });

    function close() {
      listeners.abort();
      const transform = getComputedStyle(figure).transform;
      const opacity = getComputedStyle(overlay).opacity;
      openingZoom.cancel();
      openingFade.cancel();
      figure.animate(
        [{ transform }, { transform: thumbnailTransform() }],
        { duration, easing: "ease-in", fill: "forwards" },
      );
      const fade = overlay.animate([{ opacity }, { opacity: 0 }], { duration, fill: "forwards" });
      fade.finished.then(() => overlay.remove());
      if (document.activeElement === overlay) trigger.focus({ preventScroll: true });
    }

    for (const type of ["pointermove", "pointerdown", "pointerup", "click", "wheel", "contextmenu"]) {
      window.addEventListener(type, close, options);
    }
    window.addEventListener("keydown", (keyEvent) => {
      if (keyEvent.key === "Escape" || keyEvent.key === "Tab") {
        keyEvent.preventDefault();
        close();
      }
    }, options);
    window.addEventListener("scroll", placeImage, options);
    window.addEventListener("resize", placeImage, options);
    viewport?.addEventListener("resize", placeImage, options);
    viewport?.addEventListener("scroll", placeImage, options);
    if (viewportZoom) frameless.addEventListener("change", close, options);
  });
}
