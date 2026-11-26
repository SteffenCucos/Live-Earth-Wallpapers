// Draws a print framed on a living-room wall at its true printed size, for the GUI's
// "Preview on wall" popup, fast enough to redraw while the DPI slider moves. This is a
// browser port of room_preview.py, which the command line still uses: keep the two
// in step when changing how the room looks.
'use strict';

const RoomPreview = (() => {
  const CM_PER_INCH = 2.54;
  // Room measurements are in inches, the unit DPI counts in. x runs right from the
  // middle of the wall, y up from the floor, and depth out from the wall toward the
  // camera, which looks straight at the wall from eye height.
  const EYE_HEIGHT = 60;
  const SOFA_WIDTH = 84, SOFA_DEPTH = 36, SOFA_HEIGHT = 33;
  // The frame's bottom edge hangs this far above the sofa back.
  const HANG_GAP = 9;
  const MIN_WALL_WIDTH = 170, MIN_WALL_HEIGHT = 96;
  const LAMP_DEPTH = 10;
  const PLANK_WIDTH = 5;
  const ASPECT = 3 / 2;
  const FLOOR_SHARE = 0.2;  // of the preview's height
  const LIGHT = normalised([-0.45, 0.8, 0.55]);

  // Moulding colour and how strongly its grain shows.
  const FRAMES = {
    black: [[36, 35, 34], 0.04],
    white: [[236, 234, 229], 0.015],
    oak: [[178, 136, 90], 0.09],
    walnut: [[94, 62, 42], 0.1],
  };
  const WALL = [225, 220, 210];
  const BASEBOARD = [238, 236, 230];
  const FLOOR = [146, 104, 68];
  const MAT = [246, 244, 239];
  const SOFA = [86, 96, 103];
  const SOFA_LEGS = [60, 42, 30];
  const LAMP_SHADE = [243, 233, 212];
  const LAMP_METAL = [48, 46, 44];

  // Average adult heights.
  const MAN_HEIGHT = 175 / CM_PER_INCH, WOMAN_HEIGHT = 162 / CM_PER_INCH;
  // Widest point of a figure, arms included, as a fraction of its height.
  const PERSON_HALF_WIDTH = 0.15;
  // The people are seen from behind, looking at the wall. Each figure is a list of
  // [colour, kind, points] parts painted in order, in fractions of the person's height:
  // x out from their middle, y up from the floor. A "half" is the right half of one
  // shape, mirrored for its left; a "pair" is the right one of two mirrored shapes; an
  // "ellipse" is [centre x, centre y, half width, half height].
  const MAN_SKIN = [156, 108, 80], MAN_HAIR = [48, 38, 32];
  const MAN_SWEATER = [118, 134, 108], MAN_JEANS = [70, 88, 116], MAN_SHOES = [46, 40, 38];
  const MAN = [
    [MAN_JEANS, 'half', [[0.080, 0.570], [0.097, 0.520], [0.100, 0.470], [0.094, 0.400], [0.084, 0.300],
                         [0.080, 0.200], [0.078, 0.045], [0.010, 0.045], [0.012, 0.200], [0.014, 0.300],
                         [0.013, 0.400], [0.006, 0.452], [0.000, 0.460]]],
    [MAN_SHOES, 'pair', [[0.080, 0.047], [0.084, 0.022], [0.080, 0.003], [0.072, 0.000], [0.014, 0.000],
                         [0.008, 0.003], [0.006, 0.022], [0.010, 0.047]]],
    [MAN_SKIN, 'half', [[0.033, 0.905], [0.038, 0.838], [0.000, 0.832]]],
    [MAN_SKIN, 'ellipse', [0, 0.934, 0.046, 0.066]],
    [MAN_SKIN, 'pair', [[0.043, 0.946], [0.051, 0.948], [0.055, 0.932], [0.053, 0.910], [0.045, 0.904]]],
    [MAN_HAIR, 'half', [[0.000, 1.000], [0.030, 0.995], [0.044, 0.975], [0.049, 0.945], [0.048, 0.915],
                        [0.040, 0.892], [0.022, 0.880], [0.000, 0.876]]],
    [MAN_SWEATER, 'half', [[0.000, 0.852], [0.040, 0.848], [0.078, 0.834], [0.110, 0.818], [0.116, 0.785],
                           [0.110, 0.730], [0.102, 0.670], [0.094, 0.610], [0.098, 0.560], [0.100, 0.530],
                           [0.000, 0.526]]],
    [MAN_SWEATER, 'pair', [[0.096, 0.828], [0.122, 0.818], [0.138, 0.794], [0.144, 0.740], [0.144, 0.650],
                           [0.142, 0.570], [0.139, 0.508], [0.108, 0.506], [0.104, 0.570], [0.100, 0.650],
                           [0.094, 0.730], [0.092, 0.790]]],
    [MAN_SKIN, 'pair', [[0.110, 0.512], [0.138, 0.512], [0.141, 0.470], [0.135, 0.420], [0.125, 0.396],
                        [0.114, 0.404], [0.108, 0.450]]],
  ];
  const WOMAN_SKIN = [214, 166, 134], WOMAN_HAIR = [112, 70, 44];
  const WOMAN_DRESS = [80, 124, 128], WOMAN_SHOES = [70, 48, 40];
  const WOMAN = [
    [WOMAN_SKIN, 'pair', [[0.056, 0.370], [0.064, 0.300], [0.068, 0.220], [0.058, 0.120], [0.046, 0.045],
                          [0.010, 0.045], [0.010, 0.120], [0.010, 0.220], [0.010, 0.300], [0.012, 0.370]]],
    [WOMAN_SHOES, 'pair', [[0.048, 0.047], [0.052, 0.022], [0.048, 0.003], [0.042, 0.000], [0.014, 0.000],
                           [0.008, 0.003], [0.006, 0.022], [0.010, 0.047]]],
    [WOMAN_DRESS, 'half', [[0.000, 0.846], [0.040, 0.842], [0.074, 0.832], [0.100, 0.818], [0.103, 0.780],
                           [0.097, 0.720], [0.080, 0.632], [0.090, 0.575], [0.105, 0.480], [0.118, 0.400],
                           [0.126, 0.352], [0.090, 0.344], [0.000, 0.340]]],
    [WOMAN_SKIN, 'pair', [[0.090, 0.760], [0.132, 0.760], [0.134, 0.700], [0.133, 0.640], [0.130, 0.570],
                          [0.127, 0.505], [0.130, 0.462], [0.122, 0.408], [0.110, 0.402], [0.102, 0.440],
                          [0.102, 0.505], [0.098, 0.570], [0.094, 0.640], [0.088, 0.700]]],
    [WOMAN_DRESS, 'pair', [[0.090, 0.826], [0.114, 0.816], [0.130, 0.792], [0.136, 0.745], [0.136, 0.715],
                           [0.090, 0.712], [0.088, 0.770]]],
    [WOMAN_HAIR, 'half', [[0.000, 1.000], [0.036, 0.992], [0.054, 0.963], [0.062, 0.920], [0.066, 0.860],
                          [0.070, 0.800], [0.066, 0.762], [0.040, 0.748], [0.000, 0.744]]],
  ];

  /** Size the room around a framed print and map room positions to canvas pixels. */
  class Room {
    constructor([framedWidth, framedHeight], width) {
      this.frameBottom = SOFA_HEIGHT + HANG_GAP;
      // Keep the lamp clear of frames wider than the sofa.
      this.lampX = Math.max(SOFA_WIDTH / 2 + 16, framedWidth / 2 + 14);
      // The people stand left of the sofa's front (which perspective widens a little)
      // or of the frame, whichever reaches further.
      const beside = Math.max(SOFA_WIDTH / 2 * 1.15, framedWidth / 2) + 6;
      this.womanX = -(beside + PERSON_HALF_WIDTH * WOMAN_HEIGHT);
      this.manX = this.womanX - PERSON_HALF_WIDTH * (WOMAN_HEIGHT + MAN_HEIGHT) - 3;
      const left = this.manX - PERSON_HALF_WIDTH * MAN_HEIGHT - 12;
      const right = Math.max(this.lampX + 9, framedWidth / 2) + 12;
      const wallHeight = Math.max(MIN_WALL_HEIGHT, this.frameBottom + framedHeight + Math.max(15, framedHeight * 0.15));
      const wallWidth = Math.max(MIN_WALL_WIDTH, right - left, wallHeight / (1 - FLOOR_SHARE) * ASPECT);
      // Aim between the people and the lamp rather than at the frame, so neither is cut off.
      this.cameraX = (left + right) / 2;
      this.size = [width, Math.round(width / ASPECT)];
      this.ppi = width / wallWidth;  // canvas pixels per inch, on the wall
      this.floorY = this.size[1] * (1 - FLOOR_SHARE);
      this.horizon = this.floorY - EYE_HEIGHT * this.ppi;
      // A long lens, so furniture in front of the wall isn't enlarged much beside the print.
      this.distance = wallWidth * 1.8;
      this.camera = [this.cameraX, EYE_HEIGHT, this.distance];
      // How far into the room the floor reaches at the canvas's bottom edge.
      this.floorDepth = this.distance * (1 - EYE_HEIGHT * this.ppi / (this.size[1] - this.horizon));
    }

    project(x, y, depth = 0) {
      const scale = this.ppi * this.distance / (this.distance - depth);
      return [this.size[0] / 2 + (x - this.cameraX) * scale, this.horizon + (EYE_HEIGHT - y) * scale];
    }
  }

  function normalised(vector) {
    const length = Math.hypot(...vector);
    return vector.map(component => component / length);
  }

  function dot(a, b) {
    return a.reduce((sum, value, index) => sum + value * b[index], 0);
  }

  /** Lighten toward white (amount > 0) or darken toward black (amount < 0). */
  function tint(colour, amount) {
    const target = amount > 0 ? 255 : 0, share = Math.min(Math.abs(amount), 1);
    return colour.map(channel => Math.round(channel + (target - channel) * share));
  }

  function css(colour, alpha = 1) {
    return `rgba(${colour[0]},${colour[1]},${colour[2]},${alpha})`;
  }

  /** A repeatable random sequence (mulberry32), so the floor is laid the same way every time. */
  function seeded(seed) {
    return () => {
      seed = (seed + 0x6D2B79F5) | 0;
      let value = Math.imul(seed ^ (seed >>> 15), 1 | seed);
      value = (value + Math.imul(value ^ (value >>> 7), 61 | value)) ^ value;
      return ((value ^ (value >>> 14)) >>> 0) / 4294967296;
    };
  }

  function gaussian(random) {
    return Math.sqrt(-2 * Math.log(1 - random())) * Math.cos(2 * Math.PI * random());
  }

  function linspace(start, stop, count, endpoint = true) {
    const step = (stop - start) / (endpoint ? count - 1 : count);
    return Array.from({ length: count }, (_, index) => start + index * step);
  }

  const angles = count => linspace(0, 2 * Math.PI, count, false);
  const corners = ([left, top, right, bottom]) => [[left, top], [right, top], [right, bottom], [left, bottom]];
  const inset = ([left, top, right, bottom], amount) => [left + amount, top + amount, right - amount, bottom - amount];

  function trace(ctx, polygons, dx = 0, dy = 0) {
    ctx.beginPath();
    for (const polygon of polygons) {
      polygon.forEach(([x, y], index) => index ? ctx.lineTo(x + dx, y + dy) : ctx.moveTo(x + dx, y + dy));
      ctx.closePath();
    }
  }

  function fillPolygon(ctx, polygon, style) {
    trace(ctx, [polygon]);
    ctx.fillStyle = style;
    ctx.fill();
  }

  /** Fill a polygon with a top-to-bottom gradient, optionally edged in outline. */
  function fillGradient(ctx, polygon, topColour, bottomColour, outline = null, outlineWidth = 1) {
    const ys = polygon.map(([, y]) => y);
    const fill = ctx.createLinearGradient(0, Math.min(...ys), 0, Math.max(...ys));
    fill.addColorStop(0, css(topColour));
    fill.addColorStop(1, css(bottomColour));
    fillPolygon(ctx, polygon, fill);
    if (outline) {
      ctx.lineWidth = outlineWidth;
      ctx.strokeStyle = css(outline);
      ctx.stroke();
    }
  }

  /** Fill the band between two boxes as four mitred sides, shaded top, right, bottom, left. */
  function bevel(ctx, outer, inner, colour, shades) {
    const [left, top, right, bottom] = outer, [inLeft, inTop, inRight, inBottom] = inner;
    [
      [[left, top], [right, top], [inRight, inTop], [inLeft, inTop]],
      [[right, top], [right, bottom], [inRight, inBottom], [inRight, inTop]],
      [[right, bottom], [left, bottom], [inLeft, inBottom], [inRight, inBottom]],
      [[left, bottom], [left, top], [inLeft, inTop], [inLeft, inBottom]],
    ].forEach((side, index) => fillPolygon(ctx, side, css(tint(colour, shades[index]))));
  }

  /**
   * Darken the canvas under polygons, shifted by (dx, dy) and softened by a Gaussian of
   * standard deviation blur. The shapes are drawn far off the canvas so only their
   * shadow lands on it; clip limits the shadow to that box.
   */
  function castShadow(ctx, polygons, blur, strength, dx = 0, dy = 0, clip = null) {
    const away = 2 * (ctx.canvas.width + ctx.canvas.height);
    ctx.save();
    if (clip) {
      trace(ctx, [corners(clip)]);
      ctx.clip();
    }
    ctx.shadowColor = `rgba(0,0,0,${strength})`;
    ctx.shadowBlur = 2 * blur;  // the canvas blurs by half this as a standard deviation
    ctx.shadowOffsetX = dx + away;
    ctx.shadowOffsetY = dy;
    trace(ctx, polygons, -away, 0);
    ctx.fillStyle = '#000';
    ctx.fill();
    ctx.restore();
  }

  // Layers that depend only on the canvas size, made once and reused on every redraw.
  const layers = new Map();
  function layer(name, width, height, paint) {
    const key = `${name} ${width}x${height}`;
    if (!layers.has(key)) {
      const canvas = document.createElement('canvas');
      canvas.width = width;
      canvas.height = height;
      const ctx = canvas.getContext('2d');
      const image = ctx.createImageData(width, height);
      paint(image.data, width, height);
      ctx.putImageData(image, 0, 0);
      layers.set(key, canvas);
    }
    return layers.get(key);
  }

  /** Paint with faint plaster mottling and fine grain, so it doesn't look flat. */
  function paintPlaster(data, width, height) {
    const random = seeded(1);
    const columns = Math.floor(width / 160) + 2, rows = Math.floor(height / 160) + 2;
    const mottle = Float32Array.from({ length: columns * rows }, () => gaussian(random));
    for (let y = 0; y < height; y++) {
      const down = y / (height - 1) * (rows - 1), row = Math.min(Math.floor(down), rows - 2), fy = down - row;
      for (let x = 0; x < width; x++) {
        const across = x / (width - 1) * (columns - 1), column = Math.min(Math.floor(across), columns - 2), fx = across - column;
        const corner = row * columns + column;
        const smooth = (mottle[corner] * (1 - fx) + mottle[corner + 1] * fx) * (1 - fy)
          + (mottle[corner + columns] * (1 - fx) + mottle[corner + columns + 1] * fx) * fy;
        // Three uniforms make a cheap bell curve with a standard deviation of one.
        const shade = smooth * 1.2 + (Math.random() + Math.random() + Math.random() - 1.5) * 2;
        const index = (y * width + x) * 4;
        data[index] = WALL[0] + shade;
        data[index + 1] = WALL[1] + shade;
        data[index + 2] = WALL[2] + shade;
        data[index + 3] = 255;
      }
    }
  }

  /** Fall off away from a window beyond the top left, and darken toward the corners. */
  function paintLight(data, width, height) {
    const farthest = Math.hypot(1.2, 1.3 * height / width);
    for (let y = 0; y < height; y++) {
      const down = y / (height - 1);
      for (let x = 0; x < width; x++) {
        const across = x / (width - 1);
        const window = Math.hypot(across + 0.2, (down + 0.3) * height / width);
        const edges = ((across - 0.5) ** 2 + (down - 0.5) ** 2) / 0.5;
        // Multiplied over the room, so it can only darken.
        const value = 255 * Math.min(1, 1.04 - 0.16 * window / farthest - 0.1 * edges);
        const index = (y * width + x) * 4;
        data[index] = data[index + 1] = data[index + 2] = value;
        data[index + 3] = 255;
      }
    }
  }

  function paintWall(ctx, room) {
    const [width, height] = room.size;
    ctx.drawImage(layer('plaster', width, height, paintPlaster), 0, 0);
    // Warm light from the lamp, strongest on the wall just behind its shade.
    const [lampX, lampY] = room.project(room.lampX, 63);
    const reach = 75 * room.ppi;
    const glow = ctx.createRadialGradient(lampX, lampY, 0, lampX, lampY, reach);
    for (const share of linspace(0, 1, 12)) glow.addColorStop(share, `rgba(26,16,2,${Math.exp(-(((share * reach) / (30 * room.ppi)) ** 2))})`);
    ctx.save();
    ctx.globalCompositeOperation = 'lighter';
    ctx.fillStyle = glow;
    ctx.fillRect(0, 0, width, height);
    ctx.restore();
    const top = room.project(0, 4.5)[1], cap = room.project(0, 4)[1];
    ctx.fillStyle = css(BASEBOARD);
    ctx.fillRect(0, top, width, room.floorY - top);
    ctx.fillStyle = css(tint(BASEBOARD, 0.5));
    ctx.fillRect(0, top, width, cap - top);
  }

  /** Lay planks running out from the wall, with staggered joints. */
  function paintFloor(ctx, room) {
    const random = seeded(2);
    const half = room.size[0] / 2 / room.ppi + PLANK_WIDTH;
    const nearEdge = room.floorDepth + 1;
    ctx.strokeStyle = css(tint(FLOOR, -0.35));
    ctx.lineWidth = 0.5;
    for (let left = room.cameraX - half; left < room.cameraX + half; left += PLANK_WIDTH) {
      let far = -random() * 72;
      while (far < nearEdge) {
        const near = Math.min(far + 36 + random() * 36, nearEdge);
        const tone = tint(FLOOR, gaussian(random) * 0.045);
        // Planks start out of sight behind the wall so their joints stagger.
        if (near > 0) {
          fillPolygon(ctx, [[left, Math.max(far, 0)], [left + PLANK_WIDTH, Math.max(far, 0)],
                            [left + PLANK_WIDTH, near], [left, near]].map(([x, depth]) => room.project(x, 0, depth)), css(tone));
          ctx.stroke();
        }
        far = near;
      }
    }
    // Darker where the floor meets the wall.
    const fade = ctx.createLinearGradient(0, room.floorY, 0, room.floorY + 16 * room.ppi);
    for (let step = 0; step <= 4; step++) fade.addColorStop(step / 4, `rgba(0,0,0,${0.25 * Math.exp(-step)})`);
    ctx.fillStyle = fade;
    ctx.fillRect(0, room.floorY, room.size[0], 16 * room.ppi);
  }

  /** Streak values along a moulding: fine grain over broader figure. */
  function streaks(count, random) {
    const noise = knotCount => {
      const knots = Array.from({ length: knotCount }, () => gaussian(random));
      return index => {
        const position = index / count * (knotCount - 1), knot = Math.min(Math.floor(position), knotCount - 2);
        return knots[knot] + (knots[knot + 1] - knots[knot]) * (position - knot);
      };
    };
    const fine = noise(Math.floor(count / 2) + 2), broad = noise(Math.floor(count / 12) + 2);
    return Array.from({ length: count }, (_, index) => fine(index) * 0.6 + broad(index));
  }

  /** A one-pixel strip of grain: white where the wood is lighter, black where darker. */
  function grainStrip(count, vertical, strength, random) {
    const canvas = document.createElement('canvas');
    canvas.width = vertical ? 1 : count;
    canvas.height = vertical ? count : 1;
    const ctx = canvas.getContext('2d');
    const image = ctx.createImageData(canvas.width, canvas.height);
    streaks(count, random).forEach((value, index) => {
      const shade = Math.max(-1, Math.min(1, strength * value)), tone = shade > 0 ? 255 : 0;
      image.data.set([tone, tone, tone, Math.round(Math.abs(shade) * 255)], index * 4);
    });
    ctx.putImageData(image, 0, 0);
    return canvas;
  }

  /** Streak the moulding along its length, mitred at the corners. */
  function woodGrain(ctx, outer, opening, strength, random) {
    const [left, top, right, bottom] = outer, [inLeft, inTop, inRight, inBottom] = opening;
    const width = right - left, height = bottom - top;
    // Top and bottom run across, so their streaks are rows; the sides' are columns.
    const rows = grainStrip(height, true, strength, random), columns = grainStrip(width, false, strength, random);
    for (const [piece, strip] of [
      [[[left, top], [right, top], [inRight, inTop], [inLeft, inTop]], rows],
      [[[left, bottom], [right, bottom], [inRight, inBottom], [inLeft, inBottom]], rows],
      [[[left, top], [left, bottom], [inLeft, inBottom], [inLeft, inTop]], columns],
      [[[right, top], [right, bottom], [inRight, inBottom], [inRight, inTop]], columns],
    ]) {
      ctx.save();
      trace(ctx, [piece]);
      ctx.clip();
      ctx.drawImage(strip, left, top, width, height);
      ctx.restore();
    }
  }

  function paintFrame(ctx, room, art, printInches, frame, frameWidth, mat) {
    const [colour, grain] = FRAMES[frame];
    const ppi = room.ppi;
    const artSize = printInches.map(side => Math.max(1, Math.round(side * ppi)));
    const matPx = Math.round(mat * ppi);
    const framePx = Math.max(1, Math.round(frameWidth * ppi));
    const [outerWidth, outerHeight] = artSize.map(side => side + 2 * (matPx + framePx));
    const left = Math.round(room.project(0, 0)[0] - outerWidth / 2);
    const bottom = Math.round(room.project(0, room.frameBottom)[1]);
    const outer = [left, bottom - outerHeight, left + outerWidth, bottom];
    const opening = inset(outer, framePx);
    const print = inset(opening, matPx);

    // Light from the upper left: a soft shadow down and right, and a tight contact shadow.
    castShadow(ctx, [corners(outer)], 0.8 * ppi, 0.35, 0.4 * ppi, 0.8 * ppi);
    castShadow(ctx, [corners(outer)], 0.12 * ppi, 0.4, 0.05 * ppi, 0.12 * ppi);

    // Moulding: an outer edge sloping to the wall, a flat face, and an inner lip down to
    // the glass, over a solid fill so the mitres' antialiased joins don't show the wall.
    fillPolygon(ctx, corners(outer), css(colour));
    bevel(ctx, outer, inset(outer, framePx * 0.15), colour, [0.25, -0.2, -0.45, 0.12]);
    fillPolygon(ctx, corners(inset(outer, framePx * 0.15)), css(colour));
    bevel(ctx, inset(opening, -framePx * 0.25), opening, colour, [-0.45, 0.12, 0.25, -0.2]);
    woodGrain(ctx, outer, opening, grain, seeded(3));
    fillPolygon(ctx, corners(opening), css(MAT));
    ctx.imageSmoothingQuality = 'high';
    ctx.drawImage(art, print[0], print[1], artSize[0], artSize[1]);
    if (matPx) {
      // The mat's cut edge shows as a thin bevel around the print.
      const edge = Math.max(1, Math.round(0.12 * ppi));
      bevel(ctx, inset(print, -edge), print, MAT, [-0.08, 0.03, 0.06, -0.04]);
    }

    // The lip shades the top and left of everything behind the glass.
    const [inLeft, inTop, inRight, inBottom] = opening;
    const band = framePx * 0.3 + 0.1 * ppi;
    castShadow(ctx, [[[inLeft, inTop], [inRight, inTop], [inRight, inTop + band], [inLeft + band, inTop + band],
                      [inLeft + band, inBottom], [inLeft, inBottom]]], band / 2, 0.35, 0, 0, opening);

    // A faint diagonal reflection on the glass, brightest in a band near the top left.
    const width = inRight - inLeft, height = inBottom - inTop;
    const slope = [0.6 / width, 0.4 / height], scale = slope[0] ** 2 + slope[1] ** 2;
    const sheen = ctx.createLinearGradient(inLeft, inTop, inLeft + slope[0] / scale, inTop + slope[1] / scale);
    for (const across of linspace(0, 1, 21)) {
      const value = 12 * Math.max(0, 1 - Math.abs(across - 0.3) / 0.18) ** 2 + 6 * (1 - across);
      sheen.addColorStop(across, `rgba(255,255,255,${value / 255})`);
    }
    ctx.save();
    ctx.globalCompositeOperation = 'lighter';
    ctx.fillStyle = sheen;
    ctx.fillRect(inLeft, inTop, width, height);
    ctx.restore();
  }

  /** Round a closed outline with a Catmull-Rom curve, which still passes through every point. */
  function smooth(points, steps = 6) {
    const count = points.length, curve = [];
    for (let index = 0; index < count; index++) {
      const p0 = points[(index - 1 + count) % count], p1 = points[index];
      const p2 = points[(index + 1) % count], p3 = points[(index + 2) % count];
      for (let step = 0; step < steps; step++) {
        const t = step / steps;
        curve.push([0, 1].map(axis => 0.5 * (2 * p1[axis] + (p2[axis] - p0[axis]) * t
          + (2 * p0[axis] - 5 * p1[axis] + 4 * p2[axis] - p3[axis]) * t ** 2
          + (3 * p1[axis] - p0[axis] - 3 * p2[axis] + p3[axis]) * t ** 3)));
      }
    }
    return curve;
  }

  /** Draw a person height inches tall, seen from behind, standing at the wall at x. */
  function paintPerson(ctx, room, parts, height, x) {
    // The halves start or end on the middle line; don't repeat those points.
    const mirrored = half => half.concat(half.slice().reverse().filter(([across]) => across).map(([across, up]) => [-across, up]));
    const place = (outline, mirror = 1) => smooth(outline).map(([across, up]) => room.project(x + mirror * across * height, up * height));
    const shapes = [];
    for (const [colour, kind, points] of parts) {
      if (kind === 'ellipse') {
        const [centreX, centreY, halfWidth, halfHeight] = points;
        shapes.push([colour, place(angles(32).map(angle => [centreX + halfWidth * Math.cos(angle), centreY + halfHeight * Math.sin(angle)]))]);
      } else if (kind === 'half') {
        shapes.push([colour, place(mirrored(points))]);
      } else {
        shapes.push([colour, place(points)], [colour, place(points, -1)]);
      }
    }
    const outlines = shapes.map(([, outline]) => outline);

    // A soft, offset shadow, as if standing a step in front of the wall, and one at their feet.
    castShadow(ctx, outlines, 4 * room.ppi, 0.16, 2.5 * room.ppi, 1.5 * room.ppi);
    const feet = angles(32).map(angle => room.project(x + 0.11 * height * Math.cos(angle), 0, 5 + 4 * Math.sin(angle)));
    castShadow(ctx, [feet], 1.5 * room.ppi, 0.45);

    // Lit from the upper left like the rest of the room: lighter on the left side.
    const xs = outlines.flat().map(([px]) => px);
    const left = Math.min(...xs), right = Math.max(...xs);
    for (const [colour, outline] of shapes) {
      const fill = ctx.createLinearGradient(left, 0, right, 0);
      fill.addColorStop(0, css(tint(colour, 0.1)));
      fill.addColorStop(1, css(tint(colour, -0.12)));
      fillPolygon(ctx, outline, fill);
    }
  }

  function paintLamp(ctx, room) {
    const x = room.lampX;
    const ring = (radius, y) => angles(48).map(angle => room.project(x + radius * Math.cos(angle), y, LAMP_DEPTH + radius * Math.sin(angle)));
    castShadow(ctx, [ring(8, 0)], 1.5 * room.ppi, 0.45);
    fillPolygon(ctx, ring(6, 0), css(LAMP_METAL));
    fillPolygon(ctx, ring(6, 1), css(tint(LAMP_METAL, 0.2)));
    fillPolygon(ctx, [[-0.4, 1], [0.4, 1], [0.4, 58], [-0.4, 58]].map(([side, y]) => room.project(x + side, y, LAMP_DEPTH)),
                css(tint(LAMP_METAL, 0.1)));
    // The shade's top edge reads straight at eye height; its bottom rim curves toward the camera.
    const frontRim = linspace(0, Math.PI, 24).map(angle => room.project(x + 9 * Math.cos(angle), 56, LAMP_DEPTH + 9 * Math.sin(angle)));
    const shade = [room.project(x - 7, 69, LAMP_DEPTH), room.project(x + 7, 69, LAMP_DEPTH), ...frontRim];
    // Lit from inside, brightest toward the open bottom.
    fillGradient(ctx, shade, tint(LAMP_SHADE, -0.06), tint(LAMP_SHADE, 0.4));
  }

  /** [x0, x1, y0, y1, far depth, near depth, colour] boxes for a three-seat sofa. */
  function sofaBoxes() {
    const half = SOFA_WIDTH / 2, arm = 7;
    const inner = half - arm, seat = 2 * inner / 3;
    const boxes = [
      [-half, half, 4, SOFA_HEIGHT - 3, 0, 9, SOFA],
      [-inner, inner, 4, 12, 9, SOFA_DEPTH - 2, SOFA],
      [-half, -inner, 4, 25, 0, SOFA_DEPTH, SOFA],
      [inner, half, 4, 25, 0, SOFA_DEPTH, SOFA],
    ];
    for (let index = 0; index < 3; index++) {
      const left = -inner + index * seat;
      boxes.push([left + 0.4, left + seat - 0.4, 16, SOFA_HEIGHT, 9, 16, tint(SOFA, 0.04)]);
      boxes.push([left + 0.4, left + seat - 0.4, 12, 19, 16, SOFA_DEPTH - 0.5, tint(SOFA, 0.04)]);
    }
    for (const left of [-half + 1, half - 3]) boxes.push([left, left + 2, 0, 4, SOFA_DEPTH - 3, SOFA_DEPTH - 1, SOFA_LEGS]);
    return boxes;
  }

  function paintSofa(ctx, room) {
    const half = SOFA_WIDTH / 2;
    // Contact shadow on the wall behind the back, and a soft pool on the floor beneath.
    castShadow(ctx, [[[-half, 4], [half, 4], [half, SOFA_HEIGHT - 3], [-half, SOFA_HEIGHT - 3]].map(([x, y]) => room.project(x, y))],
               3 * room.ppi, 0.35, 1.2 * room.ppi, 0.8 * room.ppi);
    castShadow(ctx, [[[-half - 1, 0], [half + 1, 0], [half + 1, SOFA_DEPTH + 1], [-half - 1, SOFA_DEPTH + 1]]
                       .map(([x, depth]) => room.project(x, 0, depth))], 2.5 * room.ppi, 0.6);

    const faces = [];
    for (const [x0, x1, y0, y1, far, near, colour] of sofaBoxes()) {
      // Each face with how much lighter its top and bottom edges look on screen, so
      // fronts round over into shadow below and tops catch light at their front edge.
      for (const [normal, points, [topShift, bottomShift]] of [
        [[0, 0, 1], [[x0, y0, near], [x1, y0, near], [x1, y1, near], [x0, y1, near]], [0.06, -0.14]],
        [[0, 1, 0], [[x0, y1, far], [x1, y1, far], [x1, y1, near], [x0, y1, near]], [-0.06, 0.05]],
        [[-1, 0, 0], [[x0, y0, far], [x0, y1, far], [x0, y1, near], [x0, y0, near]], [0.02, -0.12]],
        [[1, 0, 0], [[x1, y0, far], [x1, y1, far], [x1, y1, near], [x1, y0, near]], [0.02, -0.12]],
      ]) {
        const centre = [0, 1, 2].map(axis => points.reduce((sum, point) => sum + point[axis], 0) / points.length);
        const toCamera = room.camera.map((value, axis) => value - centre[axis]);
        if (dot(normal, toCamera) <= 0) continue;
        const brightness = (0.5 + 0.6 * Math.max(0, dot(normal, LIGHT))) / (0.5 + 0.6 * LIGHT[2]);
        const lit = tint(colour, brightness - 1);
        faces.push({ distance: Math.hypot(...toCamera), points, top: tint(lit, topShift), bottom: tint(lit, bottomShift), seam: tint(lit, -0.18) });
      }
    }
    // Paint far faces first so nearer ones cover them.
    faces.sort((a, b) => b.distance - a.distance);
    for (const face of faces) {
      fillGradient(ctx, face.points.map(point => room.project(...point)), face.top, face.bottom, face.seam, Math.max(0.5, 0.03 * room.ppi));
    }
  }

  /**
   * Draw art framed on a living-room wall at its printed size, filling canvas's width.
   * The print measures pixelSize (the full render's, even when art is a smaller copy)
   * divided by dpi. mat and frameWidth are inches.
   */
  function render(canvas, art, { dpi, pixelSize, frame = 'black', mat = 2.5, frameWidth = 1.25 }) {
    const width = canvas.width, height = Math.round(width / ASPECT);
    if (canvas.height !== height) canvas.height = height;
    const ctx = canvas.getContext('2d');
    const printInches = pixelSize.map(side => side / dpi);
    const border = 2 * (mat + frameWidth);
    const room = new Room([printInches[0] + border, printInches[1] + border], width);
    ctx.save();
    paintWall(ctx, room);
    paintFloor(ctx, room);
    paintFrame(ctx, room, art, printInches, frame, frameWidth, mat);
    paintPerson(ctx, room, MAN, MAN_HEIGHT, room.manX);
    paintPerson(ctx, room, WOMAN, WOMAN_HEIGHT, room.womanX);
    paintLamp(ctx, room);
    paintSofa(ctx, room);
    ctx.globalCompositeOperation = 'multiply';
    ctx.drawImage(layer('light', width, height, paintLight), 0, 0);
    ctx.restore();
    return room;
  }

  return { render, Room, MAN_HEIGHT, WOMAN_HEIGHT };
})();
