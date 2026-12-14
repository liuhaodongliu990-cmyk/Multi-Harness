"use strict";

// Draw in whole pixels on a small canvas. Only the actors, water and weather change each frame.
const studio = (() => {
  const scene = document.querySelector("#landscape");
  const ground = scene.getContext("2d");
  const terrain = document.createElement("canvas");
  const sky = document.createElement("canvas");
  const crew = document.querySelector("#crew");
  const reduce = matchMedia("(prefers-reduced-motion: reduce)");
  const ink = "#29254b";
  const skins = [
    ["#8662ee","#b9a0ff","#553aa7","#432f6e"],
    ["#4197ea","#87dcff","#2755ad","#29345e"],
    ["#ff9148","#ffd280","#c45537","#733d36"],
    ["#2bb79e","#90edc0","#22746e","#2b5259"],
    ["#ef719f","#ffb6c7","#ba4375","#6a3356"],
    ["#53648f","#91abd8","#344065","#352448"]
  ];
  let width, night = false, paused = reduce.matches, visible = true, tick = 0, frame = 0, last = 0;
  let seed = 84;
  const rand = n => (seed = seed * 16807 % 2147483647) % n;

  function box(c, color, x, y, w = 1, h = 1) {
    c.fillStyle = color;
    c.fillRect(Math.floor(x), Math.floor(y), w, h);
  }
  function oval(c, color, x, y, rx, ry) {
    for (let i = -ry; i <= ry; i++) {
      const w = Math.round(rx * Math.sqrt(1 - (i / (ry + .4)) ** 2));
      box(c, color, x - w, y + i, 2 * w + 1);
    }
  }
  function block(c, color, x, y, w, h, bevel = 2) {
    box(c, color, x + bevel, y, w - bevel * 2, h);
    box(c, color, x, y + bevel, w, h - bevel * 2);
    if (bevel === 2) box(c, color, x + 1, y + 1, w - 2, h - 2);
  }
  function sparkle(c, color, x, y) {
    box(c, color, x - 1, y, 3);
    box(c, color, x, y - 1, 1, 3);
  }
  function cloud(c, x, y, size) {
    const shapes = [[-21,-3,10,4],[-13,-6,9,7],[0,-10,13,11],[12,-5,9,6],[22,-2,8,3]];
    for (const [dx, dy, rx, ry] of shapes) {
      const a = x + Math.round(dx * size), b = y + Math.round(dy * size);
      const w = Math.round(rx * size), h = Math.round(ry * size);
      oval(c, night ? "#505398" : "#c5e7ff", a, b, w, h);
      oval(c, night ? "#6865a7" : "#fffcf5", a, b - 2, w, Math.max(1, h - 1));
    }
    box(c, night ? "#7470aa" : "#fffcf5", x - 34, y - 1, 68);
    box(c, night ? "#6964a9" : "#e2f6ff", x + 12, y + 3, 27);
  }

  function mountains(c, distance) {
    const colors = night ? [["#555490","#454783","#8476ab"],["#43477d","#393f72","#6964a4"]]
      : [["#aac8f1","#93b7ea","#eff6ff"],["#89b0e2","#729cda","#d3eaff"]];
    const [light, shade, snow] = colors[distance];
    let x = -52;
    while (x < width + 70) {
      const radius = 40 + rand(48), peak = 30 + 18 * distance + rand(18);
      let noise = 0;
      for (let i = -radius; i <= radius; i++) {
        noise = Math.max(-3, Math.min(3, noise + rand(3) - 1));
        const y = peak + Math.round(Math.abs(i) * .54) + noise;
        if (y >= 76) continue;
        box(c, i > 0 ? shade : light, x + i, y, 1, 76 - y);
        if (i > 0 && i % 12 < 6) box(c, light, x + i, y + rand(5), 1, 2 + rand(6));
        const cap = 10 - Math.round(Math.abs(i) * .4) + rand(4);
        if (cap > 0 && !distance) box(c, snow, x + i, y, 1, cap);
      }
      x += radius + 5;
    }
  }
  function pine(c, x, y, h, shade, sun) {
    for (let j = 0; j < h; j++) {
      const r = Math.floor((j + (j % 5) * 1.5) * .24);
      box(c, shade, x - r, y - h + j, r * 2 + 1);
      if (j % 5 && r) box(c, sun, x - r, y - h + j, r);
    }
  }
  function bush(c, x, y, r, pink = false) {
    const palette = pink ? (night ? ["#593c80","#984b92","#db74b6","#ffa0c2"]
      : ["#99518a","#ed79a6","#ffabbd","#ffe3d1"])
      : (night ? ["#252957","#273e68","#316171","#4f8b88"] : ["#22606c","#368c73","#66bb6d","#afe475"]);
    oval(c, palette[0], x, y, r, r - 1);
    oval(c, palette[1], x, y - 2, r, r - 2);
    oval(c, palette[2], x - 1, y - 3, r - 2, r - 3);
    for (let i = 0; i < r * 3; i++) {
      const dx = rand(2 * r - 3) - r + 1, dy = rand(r + 1) - r + Math.floor(Math.abs(dx) / 2);
      box(c, palette[dy < -r / 2 ? 3 : 1 + rand(3)], x + dx, y + dy, 1 + rand(3), 1 + rand(2));
    }
  }
  function blossom(c, x) {
    const wood = night ? "#322951" : "#643f5b";
    box(c, wood, x - 4, 47, 9, 44);
    box(c, "#986065", x - 3, 54, 2, 32);
    for (let i = 0; i < 16; i++) {
      box(c, wood, x - 5 - i, 72 - i, 5, 6);
      box(c, wood, x + i, 80 - i * 2, 5, 7);
      box(c, wood, x - 5 - Math.floor(i / 2), 84 + i / 2, 10 + i, 3);
    }
    for (const [dx,dy,r] of [[-24,49,15],[-11,49,16],[9,50,17],[27,48,13],[-33,42,10],
      [-16,34,17],[20,33,17],[4,34,19],[-5,22,13]]) bush(c, x + dx, dy, r, true);
  }
  function cabin(c, x) {
    const roof = night ? ["#7656a7","#614593","#483979"] : ["#9370dc","#7452bf","#513b90"];
    const dark = night ? "#2e2957" : "#523c62", plank = night ? "#a26a70" : "#cd825b";
    const cream = night ? "#e09464" : "#ffdb9c";
    box(c, dark, x - 18, 36, 8, 20);
    box(c, plank, x - 17, 35, 6, 19);
    box(c, dark, x - 19, 33, 10, 4);
    box(c, "#ef9e6e", x - 18, 34, 8, 2);
    box(c, dark, x - 26, 56, 53, 36);
    for (let j = 0; j < 9; j++) {
      box(c, plank, x - 24, 58 + j * 4, 49, 3);
      box(c, cream, x - 24, 58 + j * 4, 49);
    }
    for (let i = 0; i < 25; i++) {
      box(c, dark, x - 14 - i * .7, 38 + i, 34 + i);
      box(c, roof[i % 5 === 4 ? 2 : 1], x - 13 - i * .7, 38 + i, 33 + i);
      for (let j = 0; j < 5; j++) box(c, roof[0], x - 12 - i * .7 + rand(26 + i), 38 + i, 3);
    }
    box(c, dark, x - 32, 62, 66, 4);
    box(c, roof[0], x - 32, 62, 66);
    for (let j = 0; j <= 23; j++) {
      box(c, dark, x + 8 - j, 39 + j, 2 * j + 1, 5);
      if (j > 3) box(c, cream, x + 11 - j, 39 + j, 2 * j - 5);
      box(c, roof[0], x + 8 - j, 39 + j, 2);
      box(c, roof[0], x + 8 + j, 39 + j, 2);
    }
    for (const [dx,y,w,h] of [[-19,70,10,10],[5,52,7,7],[15,70,8,10]]) {
      box(c, dark, x + dx - 2, y - 2, w + 4, h + 4);
      box(c, night ? "#ffd864" : "#ffe681", x + dx, y, w, h);
      box(c, "#fff6b5", x + dx, y + 1, w, 2);
      box(c, dark, x + dx, y + h / 2, w);
      box(c, dark, x + dx + w / 2, y, 1, h);
    }
    block(c, dark, x - 3, 67, 14, 25);
    block(c, "#99605b", x - 1, 69, 10, 23);
    box(c, cream, x + 6, 80, 2, 2);
    box(c, dark, x - 6, 90, 20, 3);
    box(c, cream, x - 5, 90, 18);
    box(c, dark, x - 8, 93, 24, 2);
    box(c, "#f2af6f", x - 7, 93, 22);
  }
  function build() {
    const rect = scene.getBoundingClientRect();
    if (!rect.height) return;
    width = Math.round(112 * rect.width / rect.height);
    seed = 93;
    for (const canvas of [scene, sky, terrain]) {
      canvas.width = width;
      canvas.height = 112;
    }
    const c = sky.getContext("2d"), land = terrain.getContext("2d");
    const grad = c.createLinearGradient(0, 0, 0, 77);
    grad.addColorStop(0, night ? "#242858" : "#79bfff");
    grad.addColorStop(.78, night ? "#8e73b5" : "#daf5ff");
    grad.addColorStop(1, night ? "#ef96ac" : "#fff4ce");
    box(c, grad, 0, 0, width, 112);
    if (night) for (let i = 0; i < width / 4; i++) box(c, "#fff5de", rand(width), rand(47));
    const sun = Math.floor(width * .72);
    oval(c, night ? "#ffefa1" : "#fff6c4", sun, 21, 10, 10);
    if (night) oval(c, "#4a467f", sun + 4, 18, 8, 8);
    else oval(c, "#fffde2", sun, 20, 8, 8);
    mountains(land, 0);
    mountains(land, 1);
    for (let x = 0; x < width; x += 3) {
      const h = 6 + rand(5) + Math.floor(3 * Math.sin(x / 16));
      pine(land, x, 73, h, night ? "#314775" : "#549ba1", night ? "#485c86" : "#74b5ae");
    }
    box(land, night ? "#465992" : "#6ad1df", 0, 73, width, 19);
    box(land, night ? "#a18ad0" : "#ddfff8", 0, 73, width);
    for (let i = 0; i < width / 2; i++) box(land, night ? "#5c6ba7" : "#93e6ee", rand(width), 74 + rand(12), 2 + rand(9));
    for (let i = 0; i < width; i += 3) {
      if (i < width * .23 || i > width * .78)
        pine(land, i, 86, 15 + rand(21), night ? "#24365b" : "#327874", night ? "#344972" : "#479982");
      if (i % 2 === 0) bush(land, i, 88 + rand(3), 5 + rand(4));
    }
    const greens = night ? ["#416573","#386068","#234664","#272948"] : ["#beeb74","#89cd5b","#5ba25c","#3c735c"];
    box(land, greens[1], 0, 88, width, 24);
    box(land, greens[0], 0, 88, width, 5);
    box(land, greens[2], 0, 105, width, 7);
    for (let i = 0; i < width; i++) {
      const y = 88 + rand(21);
      box(land, greens[rand(3)], i, y, 1 + rand(4), 1 + rand(2));
      box(land, greens[1], i, 103, 1, 2 + rand(4));
      box(land, greens[3], i, 109 + rand(3), 1, 4);
      if (i % 16 === 0) {
        box(land, greens[3], i, y - 3, 1, 4);
        sparkle(land, ["#ffed9b","#fffde4","#ffa3bf"][rand(3)], i, y - 4);
        box(land, "#f38e51", i, y - 4);
      }
    }
    if (width > 270) {
      for (const x of [0, width - 100]) {
        box(land, "#715362", x, 85, 102, 3);
        box(land, "#f9be83", x, 85, 102);
        for (let j = 0; j < 6; j++) {
          box(land, "#725062", x + j * 18, 81, 5, 11);
          box(land, "#efac73", x + j * 18, 81, 3, 10);
        }
      }
    }
    cabin(land, Math.round(width > 355 ? width * .093 : -7));
    blossom(land, width > 350 ? width - 37 : width + 19);
    for (const start of [-2, width - 6]) {
      for (let i = 0; i < 5; i++) bush(land, start + (start < 0 ? 1 : -1) * i * 5, 92 + i, 14 - i * 2);
    }
    draw();
  }

  function head(c, skin, x, y, blink) {
    const [coat, light, trim, hair] = skins[skin];
    c.save();
    c.translate(x, y);
    const b = (color, ...args) => box(c, color, ...args);
    // Different hoods for the six portraits, including cat ears, a sprout and headphones.
    for (const side of [0, 1]) {
      c.save();
      if (side) { c.translate(24, 0); c.scale(-1, 1); }
      if (skin === 2 || skin === 5) {
        for (let i = 0; i <= 7; i++) {
          b(ink, 2, 1 + i, i + 2);
          if (i > 0) b(i > 3 ? "#ffbb9c" : light, 3, 1 + i, i);
        }
        b(ink, 2, 8, 2, 3);
      } else if (skin === 4) {
        block(c, ink, 5, -3, 5, 12);
        b(coat, 6, -2, 3, 9);
        b("#ffced8", 7, 0, 1, 7);
      } else if (skin === 1) {
        block(c, ink, 2, 3, 7, 7);
        block(c, light, 3, 4, 5, 5, 1);
        b(trim, 5, 5, 2, 2);
      }
      c.restore();
    }
    if (skin === 3) {
      b(ink, 12, -1, 1, 6);
      block(c, "#166c53", 12, -2, 7, 4, 1);
      b("#b1ed5c", 14, -2, 4, 2);
      block(c, "#166c53", 6, -1, 6, 4, 1);
      b("#73d65e", 7, -1, 4, 2);
    }
    block(c, ink, 2, 5, 20, 17);
    block(c, ink, 5, 3, 14, 20);
    b(ink, 7, 2, 10);
    block(c, coat, 3, 6, 18, 15);
    block(c, coat, 5, 4, 14, 17);
    b(light, 7, 3, 10);
    b(light, 5, 5, 5);
    b(light, 4, 6, 2, 3);
    b(trim, 18, 6, 2, 12);
    block(c, ink, 4, 9, 16, 13);
    block(c, "#ffcd99", 5, 10, 14, 11);
    block(c, "#ffe1b3", 6, 11, 12, 9);
    b(hair, 5, 10, 14, 2);
    b(hair, 5, 11, 2, 4);
    b(hair, 17, 11, 2, 3);
    b(hair, skin % 2 ? 13 : 8, 11, 3, 2);
    b(hair, skin % 2 ? 9 : 12, 11, 2, 3);
    for (const i of [8, 14]) {
      if (blink) b(ink, i, 16, 2);
      else {
        b(ink, i, 14, 2, 4);
        b("#fff", i, 14);
      }
      b("#fb947e", i === 8 ? 6 : 16, 18, 2);
    }
    b("#A54A53", 11, 18, 2);
    if (skin === 0) {
      for (const i of [0, 19]) {
        block(c, ink, i, 11, 5, 9, 1);
        b(trim, i + 1, 12, 3, 7);
        b(light, i + 1, 12, 2, 5);
      }
      b(ink, 3, 18, 2, 3);
      b(ink, 4, 20, 4);
      b(ink, 7, 19, 2, 2);
    } else if (skin === 1) {
      b(ink, 9, 6, 6, 3);
      b("#9ffff6", 10, 7, 4);
    } else if (skin === 5) {
      b(ink, 7, 14, 10);
      b(ink, 7, 15, 1, 3);
      b(ink, 16, 15, 1, 3);
    }
    c.restore();
  }

  function character(canvas, index) {
    const c = canvas.getContext("2d");
    const skin = +canvas.dataset.skin, [coat, light, trim] = skins[skin];
    const sleeping = canvas.dataset.presence === "offline";
    const working = canvas.dataset.presence === "busy";
    const motion = !paused && !reduce.matches;
    const wave = motion && (canvas.parentElement.matches(":hover, :focus-visible") || canvas.until > tick);
    const t = tick + index * 9;
    const lift = !motion ? 0 : wave ? [0,2,5,6,5,2,0,0][t % 8] : Number(t % 17 < 8);
    const b = (color, ...args) => box(c, color, ...args);
    c.clearRect(0, 0, 40, 44);
    oval(c, "#18274552", 20, 40, 12, 2);
    c.save();
    c.translate(0, -lift);
    for (const x of [13,21]) {
      block(c, ink, x, 34, 6, 7, 1);
      b(trim, x + 1, 35, 4, 4);
      b("#f4efff", x + 1, 39, 4);
    }
    block(c, ink, 11, 27, 18, 10);
    block(c, coat, 12, 28, 16, 8);
    b(trim, 13, 34, 14, 2);
    b(light, 14, 30, 12, 2);
    b("#fff5d5", 19, 31, 2, 4);
    for (const x of [9,26]) {
      if (x === 26 && wave) continue;
      block(c, ink, x, 29, 5, 8, 1);
      b("#fdbd86", x + 1, 34, 3, 2);
      b(coat, x + 1, 30, 3, 4);
    }
    head(c, skin, 8, 7, !wave && (sleeping || t % 53 === 2));
    if (wave) {
      const x = 30 + (t % 4 < 2 ? 0 : 2);
      block(c, ink, 27, 28, 7, 5, 1);
      b(coat, 28, 29, 5, 3);
      block(c, ink, x, 23, 5, 7, 1);
      b("#ffcca4", x + 1, 24, 3, 5);
      for (const [dx,dy,w] of [[0,0,3],[4,0,3],[-1,1,9],[-1,2,9],[0,3,7],[1,4,5],[2,5,3],[3,6,1]])
        b("#ff5072", 29 + dx, 6 + dy, w);
      b("#fff", 30, 7, 2);
    } else if (sleeping) {
      const y = motion ? 7 - t % 8 : 3;
      b(ink, 32, y, 5);
      b(ink, 32, y + 4, 5);
      for (let j = 1; j < 4; j++) b(ink, 36 - j, y + j);
    } else if (working) {
      block(c, ink, 12, 30, 17, 10, 1);
      b("#adb6e0", 13, 31, 15, 7);
      b("#e7edff", 13, 31, 15);
      sparkle(c, "#fff", 20, 34);
      b(ink, 11, 38, 19, 2);
      b("#d6dbff", 12, 38, 17);
      b("#ffe3b9", 11, 33 + t % 2, 2, 2);
      b("#ffe3b9", 28, 34 - t % 2, 2, 2);
      if (t % 8 < 4) sparkle(c, "#fffed5", 33, 28);
    }
    c.restore();
  }

  function draw() {
    if (!width) return;
    ground.drawImage(sky, 0, 0);
    for (let x = -100; x < width + 120; x += 116) {
      const offset = Math.floor(tick / 7) % 232;
      cloud(ground, x + offset - 116, (x + 100) % 232 ? 37 : 24, (x + 100) % 232 ? .7 : 1);
    }
    ground.drawImage(terrain, 0, 0);
    for (let i = 0; i < 5; i++) {
      const x = Math.floor(width * .093) - 14 - i + Math.floor(Math.sin((tick + i * 7) / 8) * 2);
      if (width > 355) oval(ground, "#fffaf7b0", x, 32 - ((Math.floor(tick / 3) + i * 5) % 25), 1 + i % 3, 1 + i % 3);
      const bx = (Math.floor(width * .34 + tick / 3) + 9 * i) % (width + 40) - 30;
      const by = 17 + (i % 3) * 3 + Math.floor(2 * Math.sin(tick / 8 + i));
      const wing = tick % 8 < 4 ? 1 : -1;
      box(ground, night ? "#ffdabc" : "#4473a8", bx, by, 2);
      for (const dx of [-2,2]) box(ground, night ? "#ffdabc" : "#4473a8", bx + dx, by - wing, 2);
    }
    for (let i = 0; i < 30; i++) {
      const x = ((i * 373) % width) + Math.floor(Math.sin((tick + i) / 9) * 4);
      const y = 75 + i % 7;
      if (x > .24 * width && x < .77 * width)
        box(ground, night ? "#cba5fd" : "#e6ffff", x, y, 1 + (tick + i) % 6);
      const p = (tick + i * 7) % 91;
      if (p < 72) box(ground, "#ffd3e1", width - 20 - (i * 23 % 57) - p + 4 * Math.sin(p * .3), 33 + p, 2, 1 + i % 2);
      if (night && (tick + i) % 18 < 3) sparkle(ground, "#fffda3", x, 60 + i);
    }
    crew.querySelectorAll("canvas").forEach(character);
  }
  function animate(now) {
    if (now - last >= 90) {
      tick++;
      last = now;
      draw();
    }
    frame = requestAnimationFrame(animate);
  }
  function schedule() {
    cancelAnimationFrame(frame);
    draw();
    if (visible && !paused && !reduce.matches && !document.hidden && scene.offsetHeight) frame = requestAnimationFrame(animate);
  }
  new ResizeObserver(() => { build(); schedule(); }).observe(scene);
  new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; schedule(); }).observe(scene);
  document.addEventListener("visibilitychange", schedule);
  reduce.addEventListener("change", schedule);

  const logo = document.querySelector("#logo").getContext("2d");
  box(logo, ink, 11, 2, 2, 5);
  box(logo, "#7654e8", 10, 0, 4, 4);
  block(logo, "#654ae8", 2, 5, 20, 17);
  block(logo, "#967dff", 3, 6, 18, 7);
  block(logo, "#2b235d", 4, 9, 16, 10);
  for (const x of [7,15]) box(logo, "#adf9e4", x, 11, 2, 5);
  for (const x of [0,22]) box(logo, "#6b50de", x, 11, 2, 6);
  for (const x of [5,15]) box(logo, "#4936a1", x, 22, 4, 2);

  return {
    draw,
    paintFaces() {
      document.querySelectorAll("[data-face]").forEach(canvas => {
        head(canvas.getContext("2d"), +canvas.dataset.face, 1, 3, false);
        delete canvas.dataset.face;
      });
    },
    react(name) {
      for (const btn of crew.children) {
        if (btn.dataset.member === name) btn.querySelector("canvas").until = tick + 13;
      }
    },
    night(value) { night = value; build(); },
    pause(value) { paused = value; schedule(); }
  };
})();
