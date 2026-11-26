// The sky map the GUI shows for SkyView: Aladin Lite, CDS's sky atlas, showing the chosen
// survey with a box for the area the image will cover. Dragging the sky reframes the
// image: the box stays in the middle of the map and the target follows it.
'use strict';

const SkyMap = (() => {
  const ALADIN_URL = 'https://cdn.jsdelivr.net/npm/aladin-lite@3.8.2/dist/aladin.js';
  // CDS's maps of the surveys, from ESA's mirror, which loads even where CDS's own servers
  // can't be reached. GALEX's only other mirror (NASA IRSA) blocks browsers on other sites
  // and is too slow to relay, so GALEX framing uses the visible-light map.
  const SURVEYS = {
    wise: 'https://skies.esac.esa.int/AllWISEColor',
    galex: 'https://skies.esac.esa.int/DSSColor',
    dss2: 'https://skies.esac.esa.int/DSSColor',
  };
  const ASPECT = 16 / 9;
  const state = { A: null, aladin: null, overlay: null, loading: null, centre: null, fov: null, survey: null, dragging: false, onDrag: null };

  /** The corners of a box fov degrees wide around (ra, dec), in the image's tangent-plane projection. */
  function corners(ra, dec, fov) {
    const radians = Math.PI / 180, centreRa = ra * radians, centreDec = dec * radians;
    const halfWidth = fov / 2 * radians, halfHeight = fov / ASPECT / 2 * radians;
    return [[halfWidth, halfHeight], [-halfWidth, halfHeight], [-halfWidth, -halfHeight], [halfWidth, -halfHeight]].map(([x, y]) => {
      const distance = Math.hypot(x, y), angle = Math.atan(distance);
      const cornerDec = Math.asin(Math.cos(angle) * Math.sin(centreDec) + y * Math.sin(angle) * Math.cos(centreDec) / distance);
      const cornerRa = centreRa + Math.atan2(x * Math.sin(angle),
        distance * Math.cos(centreDec) * Math.cos(angle) - y * Math.sin(centreDec) * Math.sin(angle));
      return [((cornerRa / radians) % 360 + 360) % 360, cornerDec / radians];
    });
  }

  function drawBox() {
    state.overlay.removeAll();
    state.overlay.add(state.A.polygon(corners(...state.centre, state.fov)));
  }

  /** After a drag, centre the image on the view, unless the sky didn't actually move. */
  function follow() {
    const [ra, dec] = state.aladin.getRaDec();
    if (Math.abs(ra - state.centre[0]) < 1e-6 && Math.abs(dec - state.centre[1]) < 1e-6) return;
    state.centre = [ra, dec];
    drawBox();
    state.onDrag?.(ra, dec);
  }

  /** Load Aladin Lite into element the first time it's needed; it's large, so only on demand. */
  function load(element) {
    state.loading ??= (async () => {
      const { default: A } = await import(ALADIN_URL);
      await A.init;
      state.A = A;
      state.aladin = A.aladin(element, {
        projection: 'TAN', cooFrame: 'ICRS', fov: 5, survey: SURVEYS.wise, showReticle: false, showFrame: false,
        showCooGrid: false, showLayersControl: false, showGotoControl: false, showFullscreenControl: false,
        showProjectionControl: false, showSettingsControl: false, showShareControl: false,
      });
      state.survey = SURVEYS.wise;
      state.overlay = A.graphicOverlay({ color: '#65d8d0', lineWidth: 2 });
      state.aladin.addOverlay(state.overlay);
      // Only the person dragging moves the image; moves made by show() don't.
      element.addEventListener('pointerdown', () => { state.dragging = true; }, true);
      window.addEventListener('pointerup', () => { if (state.dragging) { state.dragging = false; follow(); } });
      state.aladin.on('positionChanged', () => { if (state.dragging) follow(); });
    })();
    return state.loading;
  }

  /**
   * Show composite's survey around (ra, dec) with the box for fov degrees, zooming out or in
   * when the box would overflow or be lost. onDrag(ra, dec) hears where dragging moves it.
   */
  async function show(element, { ra, dec, fov, composite, onDrag }) {
    await load(element);
    state.onDrag = onDrag;
    const survey = SURVEYS[composite] || SURVEYS.wise;
    if (survey !== state.survey) {
      state.aladin.setImageSurvey(survey);
      state.survey = survey;
    }
    const moved = !state.centre || state.centre[0] !== ra || state.centre[1] !== dec;
    state.centre = [ra, dec];
    state.fov = fov;
    if (moved) state.aladin.gotoRaDec(ra, dec);
    const [viewWidth] = state.aladin.getFov();
    if (moved || fov > viewWidth * 0.8 || fov < viewWidth * 0.15) state.aladin.setFoV(fov * 1.8);
    drawBox();
  }

  return { show, corners };
})();
