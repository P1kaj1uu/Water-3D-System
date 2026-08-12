/* global THREE, echarts */
(() => {
  "use strict";

  const state = {
    telemetry: null,
    mode: "day",
    patrol: false,
    dragging: false,
    yaw: 0,
    pitch: 0.42,
    distance: 92,
    target: new THREE.Vector3(0, 0, 0),
    layers: { water: true, stations: true, risk: false, flow: false, rain: false },
    gates: [42, 58, 36, 0, 0],
    decision: { scenario: "moderate", recommendedScheme: null },
  };

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const clamp = (v, min, max) => Math.max(min, Math.min(max, v));

  function toast(message, icon = "✓") {
    const el = $("#toast");
    $("i", el).textContent = icon;
    $("span", el).textContent = message;
    el.classList.add("show");
    clearTimeout(toast.timer);
    toast.timer = setTimeout(() => el.classList.remove("show"), 2600);
  }

  function updateClock() {
    const now = new Date();
    $("#clock").textContent = now.toLocaleTimeString("zh-CN", { hour12: false });
    $("#date").textContent = now.toLocaleDateString("zh-CN", {
      year: "numeric", month: "2-digit", day: "2-digit", weekday: "long",
    }).replaceAll("/", "年").replace("年", "年").replace(/(\d{2})年(\d{2})/, "$1月$2日");
  }

  // ---------- Three.js hydraulic twin ----------
  const mount = $("#scene");
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x0b242b);
  scene.fog = new THREE.FogExp2(0x0b242b, 0.0115);

  const camera = new THREE.PerspectiveCamera(42, 1, 0.1, 600);
  const renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: "high-performance" });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 1.8));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;
  mount.appendChild(renderer.domElement);

  const groups = {
    terrain: new THREE.Group(),
    water: new THREE.Group(),
    structures: new THREE.Group(),
    stations: new THREE.Group(),
    risk: new THREE.Group(),
    flow: new THREE.Group(),
    rain: new THREE.Group(),
  };
  Object.values(groups).forEach((g) => scene.add(g));

  const hemi = new THREE.HemisphereLight(0x9fd9dc, 0x17231d, 1.15);
  scene.add(hemi);
  const sun = new THREE.DirectionalLight(0xd5eee8, 2.3);
  sun.position.set(-45, 60, 30);
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  sun.shadow.camera.left = sun.shadow.camera.bottom = -80;
  sun.shadow.camera.right = sun.shadow.camera.top = 80;
  scene.add(sun);

  function terrainHeight(x, z) {
    const waves = Math.sin(x * 0.105) * 3.5 + Math.cos(z * 0.13) * 3.1 + Math.sin((x + z) * 0.065) * 2.5;
    const valley = Math.max(0, 11 - Math.abs(x + z * 0.12) * 0.33);
    return waves + 5.2 - valley;
  }

  function buildTerrain() {
    const geo = new THREE.PlaneGeometry(180, 145, 88, 72);
    geo.rotateX(-Math.PI / 2);
    const pos = geo.attributes.position;
    for (let i = 0; i < pos.count; i++) {
      const x = pos.getX(i), z = pos.getZ(i);
      let y = terrainHeight(x, z);
      const reservoirBasin = x < 22 && x > -60 && Math.abs(z + 2) < 25 + (x + 55) * .1;
      if (reservoirBasin) y = Math.min(y, -2.2);
      pos.setY(i, y);
    }
    geo.computeVertexNormals();
    const colors = [];
    for (let i = 0; i < pos.count; i++) {
      const y = pos.getY(i);
      const c = new THREE.Color();
      if (y < -1) c.setHex(0x31433d);
      else if (y < 3) c.setHex(0x385044);
      else if (y < 8) c.setHex(0x435a49);
      else c.setHex(0x526452);
      c.offsetHSL(Math.sin(i * 7.31) * .018, 0, Math.cos(i) * .022);
      colors.push(c.r, c.g, c.b);
    }
    geo.setAttribute("color", new THREE.Float32BufferAttribute(colors, 3));
    const mat = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: .95, metalness: 0, flatShading: false });
    const mesh = new THREE.Mesh(geo, mat);
    mesh.receiveShadow = true;
    groups.terrain.add(mesh);

    // Topographic contour accents
    for (let r = 22; r < 80; r += 8) {
      const points = [];
      for (let a = 0; a <= 50; a++) {
        const t = (a / 50) * Math.PI * 2;
        const x = Math.cos(t) * r * 1.15;
        const z = Math.sin(t) * r * .72;
        points.push(new THREE.Vector3(x, terrainHeight(x, z) + .15, z));
      }
      const line = new THREE.LineLoop(
        new THREE.BufferGeometry().setFromPoints(points),
        new THREE.LineBasicMaterial({ color: 0x80a194, transparent: true, opacity: .07 })
      );
      groups.terrain.add(line);
    }

    // Conifer silhouettes add scale and reduce procedural sterility
    const treeGeo = new THREE.ConeGeometry(.42, 2.1, 5);
    const treeMat = new THREE.MeshStandardMaterial({ color: 0x183d32, roughness: .9 });
    const trees = new THREE.InstancedMesh(treeGeo, treeMat, 300);
    const dummy = new THREE.Object3D();
    let count = 0;
    for (let i = 0; i < 500 && count < 300; i++) {
      const x = (Math.random() - .5) * 165;
      const z = (Math.random() - .5) * 130;
      const y = terrainHeight(x, z);
      if (y < 1.8 || (x > -6 && x < 34 && Math.abs(z) < 17)) continue;
      const s = .65 + Math.random() * .7;
      dummy.position.set(x, y + 1.05 * s, z);
      dummy.scale.setScalar(s);
      dummy.rotation.y = Math.random() * Math.PI;
      dummy.updateMatrix();
      trees.setMatrixAt(count++, dummy.matrix);
    }
    trees.count = count;
    trees.castShadow = true;
    groups.terrain.add(trees);
  }

  function buildWater() {
    const shape = new THREE.Shape();
    shape.moveTo(-63, -22);
    shape.bezierCurveTo(-38, -29, -9, -20, 19, -14);
    shape.lineTo(19, 14);
    shape.bezierCurveTo(-13, 20, -38, 28, -63, 18);
    shape.bezierCurveTo(-70, 7, -70, -8, -63, -22);
    const geo = new THREE.ShapeGeometry(shape, 48);
    geo.rotateX(-Math.PI / 2);
    const mat = new THREE.MeshPhysicalMaterial({
      color: 0x176e78, roughness: .22, metalness: .15, transmission: .06,
      transparent: true, opacity: .87, clearcoat: .7, clearcoatRoughness: .22,
    });
    const water = new THREE.Mesh(geo, mat);
    water.position.y = -1.25;
    water.receiveShadow = true;
    water.name = "reservoir";
    groups.water.add(water);

    const riverGeo = new THREE.PlaneGeometry(78, 8, 45, 5);
    riverGeo.rotateX(-Math.PI / 2);
    const river = new THREE.Mesh(riverGeo, mat.clone());
    river.position.set(57, -1.8, 1);
    river.rotation.y = -.08;
    groups.water.add(river);

    // moving glints on reservoir
    const glintMat = new THREE.LineBasicMaterial({ color: 0xa1e8e5, transparent: true, opacity: .18 });
    for (let i = 0; i < 28; i++) {
      const z = -17 + Math.random() * 34;
      const x = -58 + Math.random() * 68;
      const len = 2 + Math.random() * 7;
      const line = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(x, -1.12, z), new THREE.Vector3(x + len, -1.12, z)]),
        glintMat
      );
      line.userData.speed = .015 + Math.random() * .035;
      groups.water.add(line);
    }
  }

  const gateMeshes = [];
  const flowMeshes = [];

  function box(w, h, d, color, x, y, z, parent = groups.structures) {
    const mesh = new THREE.Mesh(
      new THREE.BoxGeometry(w, h, d),
      new THREE.MeshStandardMaterial({ color, roughness: .72, metalness: .06 })
    );
    mesh.position.set(x, y, z);
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    parent.add(mesh);
    return mesh;
  }

  function buildStructures() {
    // Curved-looking main dam built from short angled segments
    const damMat = new THREE.MeshStandardMaterial({ color: 0x8b948c, roughness: .88 });
    for (let i = 0; i < 13; i++) {
      const z = -21 + i * 3.5;
      const x = 19.8 + Math.cos((i - 6) * .12) * 1.8;
      const seg = new THREE.Mesh(new THREE.BoxGeometry(4.2, 9.5, 3.65), damMat);
      seg.position.set(x, 3.3, z);
      seg.rotation.y = (i - 6) * .022;
      seg.castShadow = seg.receiveShadow = true;
      groups.structures.add(seg);
    }
    box(5.8, .45, 46, 0xa5aaa0, 20.4, 8.2, 0);
    box(3.4, 1.2, 48, 0x4e5a54, 22.6, -1.0, 0);

    // Spillway deck and five gates
    box(13, 1.0, 22, 0x919a94, 28, 2.5, 10);
    box(12, 6, 1.1, 0x76817d, 27.6, 4.5, -.6);
    box(12, 6, 1.1, 0x76817d, 27.6, 4.5, 20.6);
    for (let i = 0; i < 5; i++) {
      const z = 2 + i * 4;
      box(11.6, 6, .48, 0x53615f, 27.7, 1.9, z);
      const gate = box(.55, 4.8, 3.1, 0x42a8a8, 21.8, 2.1, z);
      gate.material = new THREE.MeshStandardMaterial({ color: 0x4bb9b7, metalness: .48, roughness: .32 });
      gate.userData.baseY = 2.1;
      gateMeshes.push(gate);
      const flow = new THREE.Mesh(
        new THREE.PlaneGeometry(14, 2.6),
        new THREE.MeshBasicMaterial({ color: 0x66d7dc, transparent: true, opacity: .32, side: THREE.DoubleSide })
      );
      flow.rotation.x = -Math.PI / 2;
      flow.position.set(35, -1.05, z);
      flow.scale.x = state.gates[i] / 100;
      groups.flow.add(flow);
      flowMeshes.push(flow);
    }

    // Powerhouse / pump station
    box(12, 5, 9, 0x65736e, -5, 3.5, -27);
    box(13, .45, 10, 0xa1aaa2, -5, 6.15, -27);
    for (let i = 0; i < 4; i++) {
      const unit = box(1.6, 2.1, .5, i === 2 ? 0x6b7270 : 0x46b9ad, -9.2 + i * 2.8, 3.5, -31.55);
      unit.userData.pump = true;
    }
    // Substation and pylons
    box(9, .3, 8, 0x485953, -16, 1.4, -31);
    for (let i = 0; i < 4; i++) {
      const pole = box(.15, 4.5, .15, 0x7e8f88, -19 + i * 2, 3.6, -31);
      pole.rotation.z = i % 2 ? .08 : -.08;
    }
    // access road
    const road = new THREE.Mesh(new THREE.PlaneGeometry(70, 3.1), new THREE.MeshStandardMaterial({ color: 0x394542, roughness: 1 }));
    road.rotation.x = -Math.PI / 2;
    road.rotation.z = .07;
    road.position.set(10, .31, -33);
    groups.structures.add(road);

    // Monitoring towers with emissive caps
    [[-35, 18], [-42, -15], [2, 26], [48, -18], [58, 20]].forEach(([x, z], idx) => {
      const g = new THREE.Group();
      const y = terrainHeight(x, z);
      const pole = box(.15, 3.2, .15, 0x8b9b95, 0, 1.6, 0, g);
      pole.castShadow = false;
      const lamp = new THREE.Mesh(
        new THREE.SphereGeometry(.25, 10, 8),
        new THREE.MeshStandardMaterial({ color: 0x7aede2, emissive: 0x3ad2cb, emissiveIntensity: 2 })
      );
      lamp.position.y = 3.25;
      g.add(lamp);
      g.position.set(x, y, z);
      g.userData.station = idx;
      groups.stations.add(g);
    });
  }

  function buildRiskAndWeather() {
    const riskMat = new THREE.MeshBasicMaterial({ color: 0xe9a85d, transparent: true, opacity: .22, side: THREE.DoubleSide, depthWrite: false });
    for (let i = 0; i < 3; i++) {
      const ring = new THREE.Mesh(new THREE.RingGeometry(2 + i * 1.6, 2.12 + i * 1.6, 40), riskMat);
      ring.rotation.x = -Math.PI / 2;
      ring.position.set(12, terrainHeight(12, 23) + .5, 23);
      groups.risk.add(ring);
    }
    groups.risk.visible = false;

    const rainCount = 1300;
    const rainGeo = new THREE.BufferGeometry();
    const positions = new Float32Array(rainCount * 3);
    for (let i = 0; i < rainCount; i++) {
      positions[i * 3] = (Math.random() - .5) * 150;
      positions[i * 3 + 1] = Math.random() * 60;
      positions[i * 3 + 2] = (Math.random() - .5) * 120;
    }
    rainGeo.setAttribute("position", new THREE.BufferAttribute(positions, 3));
    const rain = new THREE.Points(rainGeo, new THREE.PointsMaterial({ color: 0x8fd8e4, size: .11, transparent: true, opacity: .6 }));
    groups.rain.add(rain);
    groups.rain.visible = false;
  }

  buildTerrain();
  buildWater();
  buildStructures();
  buildRiskAndWeather();

  let trendChart;
  let rainChart;
  const clock3d = new THREE.Clock();
  function setCamera() {
    const cp = Math.cos(state.pitch);
    camera.position.set(
      state.target.x + Math.sin(state.yaw) * cp * state.distance,
      state.target.y + Math.sin(state.pitch) * state.distance,
      state.target.z + Math.cos(state.yaw) * cp * state.distance
    );
    camera.lookAt(state.target);
  }

  function animate() {
    requestAnimationFrame(animate);
    const t = clock3d.getElapsedTime();
    if (state.patrol && !state.dragging) state.yaw += .00065;
    setCamera();
    groups.water.children.forEach((child, i) => {
      if (child.isLine) child.material.opacity = .1 + Math.sin(t * 1.2 + i) * .07;
    });
    flowMeshes.forEach((flow, i) => {
      flow.material.opacity = state.gates[i] ? .24 + Math.sin(t * 5 + i) * .09 : 0;
      flow.position.x = 35 + Math.sin(t * 1.8 + i) * .35;
    });
    if (groups.rain.visible) {
      const p = groups.rain.children[0].geometry.attributes.position;
      for (let i = 0; i < p.count; i++) {
        let y = p.getY(i) - .72;
        if (y < -2) y = 58;
        p.setY(i, y);
      }
      p.needsUpdate = true;
    }
    groups.risk.rotation.y += .0015;
    renderer.render(scene, camera);
  }

  function resize() {
    const { clientWidth: w, clientHeight: h } = mount;
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    renderer.setSize(w, h, false);
    trendChart?.resize();
    rainChart?.resize();
  }

  renderer.domElement.addEventListener("pointerdown", (e) => {
    state.dragging = true;
    state.lastX = e.clientX;
    state.lastY = e.clientY;
    renderer.domElement.setPointerCapture(e.pointerId);
  });
  renderer.domElement.addEventListener("pointermove", (e) => {
    const rect = renderer.domElement.getBoundingClientRect();
    $("#coordinates").textContent = `E ${(119.22 + (e.clientX - rect.left) / rect.width * .14).toFixed(4)}° · N ${(30.13 + (1 - (e.clientY - rect.top) / rect.height) * .13).toFixed(4)}°`;
    if (!state.dragging) return;
    state.yaw -= (e.clientX - state.lastX) * .006;
    state.pitch = clamp(state.pitch + (e.clientY - state.lastY) * .004, .13, 1.15);
    state.lastX = e.clientX;
    state.lastY = e.clientY;
  });
  renderer.domElement.addEventListener("pointerup", () => { state.dragging = false; });
  renderer.domElement.addEventListener("wheel", (e) => {
    e.preventDefault();
    state.distance = clamp(state.distance + e.deltaY * .045, 34, 145);
  }, { passive: false });
  window.addEventListener("resize", resize);
  resize();
  animate();

  // ---------- Charts ----------
  trendChart = echarts.init($("#trendChart"), null, { renderer: "canvas" });
  const hours = Array.from({ length: 13 }, (_, i) => `${String((new Date().getHours() - 12 + i + 24) % 24).padStart(2, "0")}:00`);
  const waterData = [171.7, 171.75, 171.79, 171.82, 171.9, 171.95, 172.02, 172.08, 172.12, 172.24, 172.31, 172.36, 172.42];
  const inData = [338, 352, 347, 365, 378, 386, 401, 394, 415, 432, 448, 439, 428];
  const outData = [320, 326, 335, 341, 348, 352, 356, 362, 364, 368, 372, 374, 376];
  trendChart.setOption({
    animationDuration: 1200,
    grid: { left: 35, right: 34, top: 20, bottom: 23 },
    tooltip: { trigger: "axis", backgroundColor: "rgba(6,22,28,.96)", borderColor: "#326e73", textStyle: { color: "#cae1df", fontSize: 10 } },
    xAxis: { type: "category", data: hours, boundaryGap: false, axisLine: { lineStyle: { color: "#24434a" } }, axisTick: { show: false }, axisLabel: { color: "#55737a", fontSize: 8, interval: 2 } },
    yAxis: [
      { min: 171.5, max: 172.6, splitNumber: 3, axisLabel: { color: "#55737a", fontSize: 8 }, splitLine: { lineStyle: { color: "rgba(101,151,158,.09)" } } },
      { min: 280, max: 480, splitNumber: 3, axisLabel: { color: "#55737a", fontSize: 8 }, splitLine: { show: false } },
    ],
    series: [
      { name: "坝前水位", type: "line", data: waterData, smooth: .35, showSymbol: false, lineStyle: { color: "#4ad8d2", width: 1.5 }, areaStyle: { color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [{ offset: 0, color: "rgba(74,216,210,.22)" }, { offset: 1, color: "rgba(74,216,210,0)" }]) } },
      { name: "入库流量", type: "line", yAxisIndex: 1, data: inData, smooth: true, showSymbol: false, lineStyle: { color: "#3d9dff", width: 1 } },
      { name: "出库流量", type: "line", yAxisIndex: 1, data: outData, smooth: true, showSymbol: false, lineStyle: { color: "#5bd6a2", width: 1 } },
    ],
  });

  rainChart = echarts.init($("#rainChart"), null, { renderer: "canvas" });
  rainChart.setOption({
    grid: { left: 28, right: 10, top: 12, bottom: 19 },
    xAxis: { type: "category", data: ["北麓", "西岭", "坝址", "南谷", "东岸", "下游"], axisTick: { show: false }, axisLine: { lineStyle: { color: "#24434a" } }, axisLabel: { color: "#5b7880", fontSize: 8 } },
    yAxis: { max: 32, splitNumber: 2, axisLabel: { color: "#536f76", fontSize: 8 }, splitLine: { lineStyle: { color: "rgba(101,151,158,.08)" } } },
    series: [{ type: "bar", data: [28.4, 17.2, 12.6, 9.8, 15.3, 5.2], barWidth: 9, itemStyle: { color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [{ offset: 0, color: "#55ded8" }, { offset: 1, color: "rgba(35,111,119,.2)" }]), borderRadius: [1, 1, 0, 0] } }],
  });

  // ---------- Business pages ----------
  const pageNames = {
    overview: "综合态势", dispatch: "防洪调度", engineering: "工程运行",
    hydrology: "水雨情势", inspection: "智能巡检", decision: "决策会商",
  };
  let moduleCharts = [];
  let moduleRenderId = 0;
  window.addEventListener("resize", () => moduleCharts.forEach((chart) => chart.resize()));

  const templates = {
    dispatch: () => `<div class="business-view dispatch-view">
      <header class="module-mast">
        <div class="module-heading"><h2>流域防洪联合调度</h2></div>
        <div class="module-actions"><span>当前响应等级 <b>Ⅳ级</b></span><button class="active" data-action="dispatch-live">实时调度</button><button data-action="dispatch-simulation">方案推演</button><button data-action="dispatch-report">生成调度简报</button></div>
      </header>
      <div class="module-grid">
        <section class="module-card dispatch-conditions">
          <div class="card-head"><h3>调度边界条件</h3><span class="data-badge">动态更新</span></div>
          <div class="condition-hero"><span>未来 24h 预报入库洪峰</span><strong id="dispatchPeak">-- <em>m³/s</em></strong><p id="dispatchPeakTime">正在读取预报结果</p></div>
          <div class="condition-list">
            <div class="condition-row"><i>水</i><span><b>起调水位</b><small>汛限水位 171.50m</small></span><strong id="dispatchLevel">--<em>m</em></strong></div>
            <div class="condition-row"><i>雨</i><span><b>面雨量预报</b><small>未来 24 小时</small></span><strong id="dispatchRain">--<em>mm</em></strong></div>
            <div class="condition-row"><i>库</i><span><b>防洪库容</b><small>当前可用</small></span><strong>1.34<em>亿m³</em></strong></div>
            <div class="condition-row"><i>安</i><span><b>下游安全泄量</b><small>青峦镇控制断面</small></span><strong>520<em>m³/s</em></strong></div>
          </div>
          <div class="scheme-box"><small>推荐执行方案</small><b id="dispatchRecommended">正在比选</b><button data-action="run-scheme">启动方案推演</button></div>
        </section>
        <section class="module-card dispatch-map">
          <div class="card-head"><h3>洪水演进与控制断面</h3><small>预报时段 24h · 10min 步长</small></div>
          <div class="river-route"></div>
          <div class="route-node node-a"><i></i><span>青峦水库<b>428 m³/s</b></span></div>
          <div class="route-node node-b"><i></i><span>峡口断面<b>391 m³/s</b></span></div>
          <div class="route-node node-c"><i></i><span>青峦镇<b>368 m³/s</b></span></div>
          <div class="route-node node-d"><i></i><span>汇河口<b>352 m³/s</b></span></div>
        </section>
        <section class="module-card dispatch-plan">
          <div class="card-head"><h3>调度指令链</h3><small><b>4</b> 个执行节点</small></div>
          <div class="plan-steps" id="dispatchSteps">
            <div class="plan-step"><i>01</i><div><b>降低电站出力</b><small>预留机组旋转备用</small></div><em>已执行</em></div>
            <div class="plan-step"><i>02</i><div><b>G01—G03 联合启闸</b><small>目标开度 45% / 60% / 40%</small></div><em>执行中</em></div>
            <div class="plan-step"><i>03</i><div><b>下游河道预警</b><small>覆盖沿线 4 个乡镇</small></div><em>待确认</em></div>
            <div class="plan-step"><i>04</i><div><b>洪峰后闭闸</b><small>依据实测流量动态触发</small></div><em>未开始</em></div>
          </div>
        </section>
        <section class="module-card dispatch-timeline"><div class="card-head"><h3>入库洪水与泄流过程</h3><small>方案 A3 演算结果</small></div><div class="module-chart" id="dispatchChart"></div></section>
        <section class="module-card dispatch-gates">
          <div class="card-head"><h3>闸门执行状态</h3><small>PLC 回传正常</small></div>
          <div class="mini-gates">${[42, 58, 36, 0, 0].map((v, i) => `<div class="mini-gate"><div class="shaft"><i style="--open:${v}%"></i></div><b>G0${i + 1}</b><small>${v}%</small></div>`).join("")}</div>
        </section>
      </div>
    </div>`,
    engineering: () => `<div class="business-view engineering-view">
      <header class="module-mast">
        <div class="module-heading"><h2>水工建筑物运行管理</h2></div>
        <div class="module-actions"><span>工程综合安全 <b>正常</b></span><button class="active">主体工程</button><button data-action="load-supply">供水计划</button><button data-action="shift-handover">交接班摘要</button></div>
      </header>
      <div class="module-grid">
        <section class="module-card asset-tree">
          <div class="card-head"><h3>工程资产健康度</h3><small id="operationAssetCount">读取资产台账</small></div>
          <div class="asset-score"><div class="score-ring"><strong id="operationHealth">--</strong><small>综合健康度</small></div><div><span>检修候选</span><strong id="maintenanceCount">--</strong><small id="maintenanceHours">正在计算计划</small></div></div>
          <div class="asset-list">
            ${[["坝", "挡水建筑物", "主坝 · 副坝", "98.6"], ["泄", "泄洪建筑物", "溢洪道 · 放空洞", "95.2"], ["机", "机电金结", "闸门 · 启闭机", "94.8"], ["电", "电气系统", "主变 · 开关站", "97.1"], ["测", "安全监测", "渗压 · 位移 · 应力", "96.5"]].map(x => `<div class="asset-item"><i>${x[0]}</i><div><b>${x[1]}</b><small>${x[2]}</small></div><strong>${x[3]}</strong></div>`).join("")}
          </div>
        </section>
        <section class="module-card dam-section">
          <div class="card-head"><h3>主坝安全监测剖面 K0+148</h3><small>垂直位移放大 200 倍</small></div>
          <div class="section-viz">
            <div class="reservoir-fill"></div><div class="dam-slice"></div><div class="seepage-line"></div>
            <span class="sensor-pin sensor-1"><i></i>渗压 P12 · 82.4kPa</span><span class="sensor-pin sensor-2"><i></i>位移 D08 · 1.26mm</span><span class="sensor-pin sensor-3"><i></i>应力 S05 · 0.42MPa</span>
            <div class="section-legend">浸润线高程 <b>154.32m</b><br>设计控制线 <b>156.80m</b></div>
          </div>
        </section>
        <section class="module-card work-orders">
          <div class="card-head"><h3>运维工单</h3><small id="operationOrderSummary">读取中</small></div>
          <div class="order-list" id="operationOrders">
            <div class="order"><div><b>G03 启闭机减速箱异响复核</b><small>东岸溢洪道 · 机械班组</small></div><em>处理中</em><time>计划完成 16:30</time></div>
            <div class="order"><div><b>坝顶廊道照明回路检修</b><small>主坝 EL.180 · 电气班组</small></div><em>待接单</em><time>计划完成 明日 10:00</time></div>
            <div class="order"><div><b>P12 渗压计数据校核</b><small>灌浆廊道 · 监测班组</small></div><em>复核中</em><time>计划完成 17:45</time></div>
          </div>
        </section>
        <section class="module-card health-trend"><div class="card-head"><h3>坝体监测量变化过程</h3><small>近 30 日</small></div><div class="module-chart" id="engineeringChart"></div></section>
        <section class="module-card sensor-health">
          <div class="card-head"><h3>综合运营联动</h3><small id="incidentSummary">事件指挥台读取中</small></div>
          <div class="sensor-grid" id="operationMetrics">${[["巡检任务", "--"], ["巡检缺陷", "--"], ["活动事件", "--"], ["超时步骤", "--"], ["待处理工单", "--"], ["超期工单", "--"]].map(x => `<div class="sensor-cell"><b>${x[1]}</b><small>${x[0]}</small></div>`).join("")}</div>
        </section>
      </div>
    </div>`,
    hydrology: () => `<div class="business-view hydrology-view">
      <header class="module-mast">
        <div class="module-heading"><h2>水雨情监测预报</h2></div>
        <div class="module-actions"><span>资料完整率 <b id="hydroQuality">--</b></span><button class="active" data-action="hydro-live">实时雨情</button><button data-action="hydro-forecast">水情预报</button><button data-action="export-hydro">导出水情报表</button></div>
      </header>
      <div class="module-grid">
        <section class="module-card weather-summary">
          <div class="card-head"><h3>流域气象</h3><small>青峦坝址站</small></div>
          <div class="weather-now"><div><span>当前气温</span><strong>24<em>℃</em></strong><p>阵雨转阴</p></div><i class="weather-glyph">◒</i></div>
          <div class="weather-facts"><div class="weather-fact"><span>相对湿度</span><b>87%</b></div><div class="weather-fact"><span>风向风速</span><b>SE 2.4m/s</b></div><div class="weather-fact"><span>本站气压</span><b>1002.8hPa</b></div><div class="weather-fact"><span>能见度</span><b>8.6km</b></div></div>
          <div class="station-rank"><span>近 1h 最大雨量站</span><strong>青峦北麓 R03</strong><em>28.4 mm</em></div>
        </section>
        <section class="module-card radar-map">
          <div class="card-head"><h3>流域雷达降雨融合图</h3><small>更新时间 23:47 · 1km 网格</small></div>
          <div class="radar-field"><div class="radar-sweep"></div><i class="radar-site"></i><div class="radar-scale"><span>0</span><i></i><span>50mm</span></div></div>
        </section>
        <section class="module-card station-table">
          <div class="card-head"><h3>水文站实时监测</h3><small>超限站点 0</small></div>
          <div class="hydro-table" id="hydroStationRows"><div class="decision-empty">正在读取测站数据</div></div>
        </section>
        <section class="module-card rain-forecast"><div class="card-head"><h3>流域面雨量过程</h3><small>实测 + 预报 12h</small></div><div class="module-chart" id="hydrologyChart"></div></section>
        <section class="module-card forecast-card"><div class="card-head"><h3>未来五日降雨</h3><small>累计 86.4mm</small></div><div class="forecast-bars">${[["今天", 28, 75], ["明天", 34, 92], ["周五", 12, 38], ["周六", 8, 25], ["周日", 4, 13]].map(x => `<div class="forecast-day"><i style="--h:${x[2]}px"></i><b>${x[1]}mm</b>${x[0]}</div>`).join("")}</div></section>
      </div>
    </div>`,
    inspection: () => `<div class="business-view inspection-view">
      <header class="module-mast">
        <div class="module-heading"><h2>空天地一体化智能巡检</h2></div>
        <div class="module-actions"><span>在线巡检终端 <b>18 / 19</b></span><button class="active" data-action="inspection-live">实时巡检</button><button data-action="inspection-defects">缺陷台账</button><button data-action="patrol-task">创建巡检任务</button></div>
      </header>
      <div class="module-grid">
        <section class="module-card patrol-state">
          <div class="card-head"><h3>无人机巡检任务</h3><span class="data-badge" id="inspectionState">载入中</span></div>
          <div class="drone-status"><div class="drone-orbit"><i>✣</i></div><div><strong id="inspectionTitle">UAV-03 · 坝区巡检</strong><small id="inspectionRoute">航线 LJ-XJ-0729-04</small><b id="inspectionProgress">--% 完成</b></div></div>
          <div class="route-progress"><span>航线进度 <b>3.8 / 5.6 km</b></span><div class="progress-track"><i></i></div>
            <div class="patrol-point done"><i></i><div><b>左坝肩边坡</b><small>已采集 42 张影像</small></div><em>正常</em></div>
            <div class="patrol-point done"><i></i><div><b>坝顶启闭机房</b><small>温度 36.2℃</small></div><em>正常</em></div>
            <div class="patrol-point"><i></i><div><b>下游坝面</b><small>正在识别表观缺陷</small></div><em>巡检中</em></div>
            <div class="patrol-point"><i></i><div><b>右岸溢洪道</b><small>预计 8 分钟后到达</small></div><em>待执行</em></div>
          </div><button class="patrol-btn" data-action="take-control">接管巡检视角</button>
        </section>
        <section class="module-card camera-wall">
          <div class="card-head"><h3>重点部位实时视频</h3><small>4 路画面 · 低延时专网</small></div>
          <div class="camera-grid">${["大坝下游面 CAM-06", "溢洪道 CAM-12", "主坝廊道 CAM-18", "右坝肩 CAM-03"].map((x, i) => `<div class="camera-feed"><span><i></i>${x}</span><time>23:47:${12 + i}</time>${i === 0 ? '<div class="focus-bracket"></div>' : ""}</div>`).join("")}</div>
        </section>
        <section class="module-card ai-results">
          <div class="card-head"><h3>实时识别结果</h3><small>今日发现 3 项</small></div>
          <div class="recognition-list">
            <div class="recognition"><i>裂</i><div><b>疑似表面细微裂缝</b><small>下游坝面 K0+182 · 已复核</small></div><em>92.6%</em></div>
            <div class="recognition"><i>温</i><div><b>轴承温升偏高</b><small>G03 启闭机 · 持续 8 分钟</small></div><em>88.4%</em></div>
            <div class="recognition"><i>障</i><div><b>廊道临时堆放物</b><small>EL.146 灌浆廊道 · 待清理</small></div><em>96.1%</em></div>
            <div class="recognition"><i>渗</i><div><b>坝脚渗水状态</b><small>流量与水色均正常</small></div><em>正常</em></div>
          </div>
        </section>
        <section class="module-card defect-chart"><div class="card-head"><h3>近 30 日缺陷闭环统计</h3><small>闭环率 94.8%</small></div><div class="module-chart" id="inspectionChart"></div></section>
        <section class="module-card inspection-log">
          <div class="card-head"><h3>任务动态</h3><small>自动刷新</small></div>
          <div class="log-lines"><div class="log-line"><time>23:46:52</time><span>完成坝顶机房红外测温</span><em>正常</em></div><div class="log-line"><time>23:45:18</time><span>发现下游坝面疑似裂缝</span><em>已标记</em></div><div class="log-line"><time>23:42:06</time><span>UAV-03 切换至航点 P12</span><em>完成</em></div></div>
        </section>
      </div>
    </div>`,
    decision: () => `<div class="business-view decision-view">
      <header class="module-mast">
        <div class="module-heading"><h2>洪水预报调度会商</h2></div>
        <div class="module-actions">
          <span id="decisionTime">计算基准 --:--</span>
          <label class="scenario-select">预报场景
            <select id="scenarioSelect"><option value="light">小雨</option><option value="moderate" selected>中雨</option><option value="heavy">大雨</option><option value="extreme">极端降雨</option></select>
          </label>
          <button data-action="refresh-decision">重新演算</button>
          <button data-action="meeting-record">生成会商纪要</button>
        </div>
      </header>
      <div class="decision-grid">
        <section class="module-card decision-summary">
          <div class="card-head"><h3>预报边界与演算结论</h3><span class="data-badge" id="forecastConfidence">计算中</span></div>
          <div class="decision-kpis">
            <div><span>24h 累计面雨量</span><strong id="decisionRain">--</strong><em>mm</em></div>
            <div><span>预报入库洪峰</span><strong id="decisionPeakInflow">--</strong><em>m³/s</em></div>
            <div><span>最高库水位</span><strong id="decisionPeakLevel">--</strong><em>m</em></div>
            <div><span>综合安全指数</span><strong id="decisionRiskScore">--</strong><em>分</em></div>
            <div><span>遥测数据质量</span><strong id="decisionQuality">--</strong><em>分</em></div>
          </div>
          <div class="decision-conclusion"><i></i><div><small>会商建议</small><p id="decisionConclusion">正在调用水文预报和风险评估模型……</p></div></div>
        </section>
        <section class="module-card decision-process">
          <div class="card-head"><h3>预报水位与不确定性区间</h3><small>逐时滚动 · 90% 置信带</small></div>
          <div class="module-chart" id="decisionForecastChart"></div>
        </section>
        <section class="module-card scheme-comparison">
          <div class="card-head"><h3>调度方案比选</h3><small>防洪安全 / 下游约束 / 闸门动作</small></div>
          <div class="scheme-table-head"><span>方案</span><span>评分</span><span>最高水位</span><span>最大泄量</span><span>安全裕度</span><span>操作</span></div>
          <div id="schemeComparison" class="scheme-comparison-body"><div class="decision-empty">正在执行多目标方案比选……</div></div>
        </section>
        <section class="module-card decision-risk">
          <div class="card-head"><h3>风险因子分解</h3><small id="riskLevel">评估中</small></div>
          <div id="riskFactors" class="risk-factor-list"></div>
        </section>
        <section class="module-card decision-audit">
          <div class="card-head"><h3>会商与执行台账</h3><small id="ledgerSummary">读取中</small></div>
          <div id="decisionLedger" class="decision-ledger"><div class="decision-empty">正在读取业务台账</div></div>
        </section>
      </div>
    </div>`,
  };

  function baseChart(id, option) {
    const node = document.getElementById(id);
    if (!node) return;
    const chart = echarts.init(node, null, { renderer: "canvas" });
    chart.setOption(option);
    moduleCharts.push(chart);
  }

  const chartTheme = {
    grid: { left: 38, right: 20, top: 21, bottom: 25 },
    xAxis: { type: "category", axisLine: { lineStyle: { color: "#29464d" } }, axisTick: { show: false }, axisLabel: { color: "#5e7a81", fontSize: 8 } },
    yAxis: { type: "value", axisLabel: { color: "#5e7a81", fontSize: 8 }, splitLine: { lineStyle: { color: "rgba(101,151,158,.08)" } } },
    tooltip: { trigger: "axis", backgroundColor: "rgba(6,22,28,.96)", borderColor: "#326e73", textStyle: { color: "#cae1df", fontSize: 10 } },
  };

  function initModuleCharts(page) {
    if (page === "dispatch") baseChart("dispatchChart", {
      ...chartTheme, legend: { right: 12, top: 4, textStyle: { color: "#668188", fontSize: 8 } }, xAxis: { ...chartTheme.xAxis, data: ["00", "03", "06", "09", "12", "15", "18", "21", "24"] }, series: [
        { name: "入库流量", type: "line", smooth: true, showSymbol: false, data: [428, 470, 562, 685, 640, 548, 476, 421, 385], lineStyle: { color: "#58cbd8" }, areaStyle: { color: "rgba(88,203,216,.12)" } },
        { name: "控制泄量", type: "line", smooth: true, showSymbol: false, data: [376, 410, 458, 515, 520, 510, 465, 420, 380], lineStyle: { color: "#e7b764" } }
      ]
    });
    if (page === "engineering") baseChart("engineeringChart", {
      ...chartTheme, xAxis: { ...chartTheme.xAxis, data: ["07/01", "07/06", "07/11", "07/16", "07/21", "07/26", "今日"] }, series: [
        { type: "line", smooth: true, showSymbol: false, data: [1.02, 1.08, 1.15, 1.12, 1.18, 1.22, 1.26], lineStyle: { color: "#5bd6a2" }, areaStyle: { color: "rgba(91,214,162,.1)" } },
        { type: "line", smooth: true, showSymbol: false, data: [.38, .39, .4, .4, .41, .42, .42], lineStyle: { color: "#5b9fd6" } }
      ]
    });
    if (page === "hydrology") baseChart("hydrologyChart", {
      ...chartTheme, xAxis: { ...chartTheme.xAxis, data: ["18", "20", "22", "00", "02", "04", "06", "08", "10", "12"] }, series: [
        { type: "bar", barWidth: 10, data: [2, 6, 12, 18, 28, 21, 14, 9, 4, 1], itemStyle: { color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [{ offset: 0, color: "#68baff" }, { offset: 1, color: "rgba(49,102,148,.18)" }]) } },
        { type: "line", smooth: true, showSymbol: false, data: [1, 4, 9, 15, 25, 24, 16, 11, 6, 2], lineStyle: { color: "#64d4c8" } }
      ]
    });
    if (page === "inspection") baseChart("inspectionChart", {
      ...chartTheme, legend: { right: 12, top: 4, textStyle: { color: "#668188", fontSize: 8 } }, xAxis: { ...chartTheme.xAxis, data: ["表面缺陷", "机电异常", "环境障碍", "渗漏异常", "通信故障"] }, series: [
        { name: "发现", type: "bar", barWidth: 12, data: [12, 8, 6, 3, 4], itemStyle: { color: "#c39555" } },
        { name: "已闭环", type: "bar", barWidth: 12, data: [11, 8, 6, 2, 4], itemStyle: { color: "#4e9f83" } }
      ]
    });
    if (page === "decision") baseChart("decisionForecastChart", {
      ...chartTheme,
      legend: { right: 12, top: 4, textStyle: { color: "#668188", fontSize: 8 } },
      xAxis: { ...chartTheme.xAxis, data: [] },
      yAxis: { ...chartTheme.yAxis, min: 170.5, max: 175.5 },
      series: [
        { name: "预报水位", type: "line", smooth: true, showSymbol: false, data: [], lineStyle: { color: "#58cbd8", width: 2 } },
        { name: "置信上界", type: "line", smooth: true, showSymbol: false, data: [], lineStyle: { color: "rgba(231,183,100,.65)", type: "dashed" } },
        { name: "置信下界", type: "line", smooth: true, showSymbol: false, data: [], lineStyle: { color: "rgba(91,214,162,.55)", type: "dashed" } },
      ],
    });
  }

  async function fetchJson(url, options) {
    const response = await fetch(url, options);
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.message || `请求失败 (${response.status})`);
    return payload;
  }

  function escapeText(value) {
    const node = document.createElement("span");
    node.textContent = String(value ?? "");
    return node.innerHTML;
  }

  function renderSchemeComparison(schemes, recommendedId) {
    const container = $("#schemeComparison");
    if (!container) return;
    container.innerHTML = schemes.map((scheme) => `<div class="scheme-compare-row ${scheme.scheme_id === recommendedId ? "recommended" : ""}">
      <span><b>${scheme.name}</b><small>${scheme.scheme_id === recommendedId ? "推荐方案" : scheme.strategy}</small></span>
      <strong>${scheme.score}</strong>
      <span>${scheme.peak_level.toFixed(2)}m</span>
      <span>${scheme.peak_outflow.toFixed(1)}m³/s</span>
      <span class="${scheme.minimum_margin < 0 ? "negative" : "positive"}">${scheme.minimum_margin > 0 ? "+" : ""}${scheme.minimum_margin.toFixed(1)}</span>
      <button data-scheme-id="${scheme.scheme_id}">预制执行票</button>
    </div>`).join("");
    $$('[data-scheme-id]', container).forEach((button) => button.addEventListener("click", async () => {
      const scenario = $("#scenarioSelect")?.value || "moderate";
      button.disabled = true;
      try {
        const ticket = await fetchJson("/api/execution-tickets", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ scheme_id: button.dataset.schemeId, scenario, operator: "运行值班员" }),
        });
        toast(`执行票 ${ticket.ticket_id} 已预制，共 ${ticket.steps.length} 个控制节点`);
        await refreshDecisionLedger();
      } catch (error) {
        toast(error.message, "!");
      } finally {
        button.disabled = false;
      }
    }));
  }

  function renderRiskFactors(assessment) {
    const container = $("#riskFactors");
    if (!container) return;
    $("#riskLevel").textContent = `${assessment.level} · ${assessment.overall_score}分`;
    container.innerHTML = assessment.factors.map((factor) => `<div class="risk-factor-row" title="${factor.recommendation}">
      <span><b>${factor.name}</b><small>${factor.evidence}</small></span>
      <i><b style="width:${factor.score}%"></b></i>
      <em>${factor.score}</em>
    </div>`).join("");
  }

  const ticketStateNames = {
    prepared: "待复核", reviewed: "已复核", issued: "已下达",
    executing: "执行中", completed: "已完成", cancelled: "已取消",
  };

  const ticketNextState = {
    prepared: ["reviewed", "复核"], reviewed: ["issued", "下达"],
    issued: ["executing", "开始执行"], executing: ["completed", "完成"],
  };

  function renderDecisionLedger(meetings, tickets) {
    const container = $("#decisionLedger");
    if (!container) return;
    $("#ledgerSummary").textContent = `${meetings.length} 条会商 · ${tickets.length} 张执行票`;
    const records = [
      ...meetings.map((item) => ({ ...item, ledgerType: "meeting", sortTime: item.created_at })),
      ...tickets.map((item) => ({ ...item, ledgerType: "ticket", sortTime: item.updated_at })),
    ].sort((a, b) => b.sortTime.localeCompare(a.sortTime)).slice(0, 5);
    if (!records.length) {
      container.innerHTML = '<div class="decision-empty">暂无记录，可先保存本次会商或预制执行票</div>';
      return;
    }
    container.innerHTML = records.map((item) => {
      if (item.ledgerType === "meeting") {
        const action = item.status === "draft"
          ? `<button data-sign-meeting="${item.meeting_id}">签发</button>`
          : `<div class="ledger-actions"><button data-download-meeting="${item.meeting_id}">纪要</button><button data-meeting-ticket="${item.meeting_id}" data-meeting-scheme="${item.scheme_id}" data-meeting-scenario="${item.scenario}">制票</button></div>`;
        return `<div class="ledger-entry meeting-entry">
          <i>会</i><span><b>${escapeText(item.title)}</b><small>${escapeText(item.scheme_name)} · ${item.attendees.length} 人</small></span>
          <em class="${item.status}">${item.status === "signed" ? "已签发" : "待签发"}</em>${action}</div>`;
      }
      const next = ticketNextState[item.state];
      const action = next ? `<button data-ticket="${item.ticket_id}" data-next-state="${next[0]}">${next[1]}</button>` : "";
      return `<div class="ledger-entry ticket-entry">
        <i>票</i><span><b>${escapeText(item.scheme_name)}</b><small>${item.current_step}/${item.steps.length} 节点 · ${escapeText(item.ticket_id)}</small></span>
        <em class="${item.state}">${ticketStateNames[item.state] || item.state}</em>${action}</div>`;
    }).join("");
    $$('[data-sign-meeting]', container).forEach((button) => button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        await fetchJson(`/api/meetings/${button.dataset.signMeeting}/sign`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ operator: "防洪值班长" }),
        });
        toast("会商记录已签发，可下载正式纪要");
        await refreshDecisionLedger();
      } catch (error) { toast(error.message, "!"); }
    }));
    $$('[data-download-meeting]', container).forEach((button) => button.addEventListener("click", () => {
      window.location.assign(`/api/meetings/${button.dataset.downloadMeeting}/report`);
    }));
    $$('[data-meeting-ticket]', container).forEach((button) => button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        const ticket = await fetchJson("/api/execution-tickets", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            meeting_id: button.dataset.meetingTicket,
            scheme_id: button.dataset.meetingScheme,
            scenario: button.dataset.meetingScenario,
            operator: "运行值班员",
          }),
        });
        toast(`正式执行票 ${ticket.ticket_id} 已生成`);
        await refreshDecisionLedger();
      } catch (error) { toast(error.message, "!"); }
    }));
    $$('[data-ticket]', container).forEach((button) => button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        const ticket = await fetchJson(`/api/execution-tickets/${button.dataset.ticket}/transition`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ state: button.dataset.nextState, operator: "运行值班员" }),
        });
        toast(`执行票已更新为“${ticketStateNames[ticket.state]}”`);
        await refreshDecisionLedger();
      } catch (error) { toast(error.message, "!"); }
    }));
  }

  async function refreshDecisionLedger() {
    if (!$("#decisionLedger")) return;
    try {
      const [meetings, tickets] = await Promise.all([
        fetchJson("/api/meetings?limit=10"),
        fetchJson("/api/execution-tickets?limit=10"),
      ]);
      renderDecisionLedger(meetings, tickets);
    } catch (error) {
      $("#decisionLedger").innerHTML = `<div class="decision-empty">台账读取失败：${escapeText(error.message)}</div>`;
    }
  }

  async function hydrateDecision() {
    const scenarioSelect = $("#scenarioSelect");
    if (!scenarioSelect) return;
    const scenario = scenarioSelect.value;
    const refreshButton = $('[data-action="refresh-decision"]');
    if (refreshButton) refreshButton.disabled = true;
    $("#decisionConclusion").textContent = "正在执行降雨产流、洪水演进、调度比选和风险评估……";
    try {
      const [forecast, dispatch, risk, quality, meetings, tickets] = await Promise.all([
        fetchJson(`/api/forecast?scenario=${scenario}&hours=24`),
        fetchJson(`/api/dispatch/schemes?scenario=${scenario}&hours=24`),
        fetchJson(`/api/risk-assessment?scenario=${scenario}`),
        fetchJson("/api/data-quality"),
        fetchJson("/api/meetings?limit=10"),
        fetchJson("/api/execution-tickets?limit=10"),
      ]);
      if (!$("#scenarioSelect") || $("#scenarioSelect").value !== scenario) return;
      $("#decisionTime").textContent = `计算基准 ${new Date(forecast.generated_at).toLocaleTimeString("zh-CN", { hour12: false })}`;
      $("#forecastConfidence").textContent = `可信度 ${forecast.summary.confidence}%`;
      $("#decisionRain").textContent = forecast.summary.total_rainfall.toFixed(1);
      $("#decisionPeakInflow").textContent = forecast.summary.peak_inflow.toFixed(1);
      $("#decisionPeakLevel").textContent = forecast.summary.peak_level.toFixed(2);
      $("#decisionRiskScore").textContent = risk.overall_score.toFixed(1);
      $("#decisionQuality").textContent = quality.score.toFixed(1);
      const recommended = dispatch.schemes.find((item) => item.scheme_id === dispatch.recommended_scheme_id);
      state.decision = { scenario, recommendedScheme: recommended, quality };
      $("#decisionConclusion").textContent = `${risk.conclusion} 当前推荐“${recommended?.name || "均衡泄洪方案"}”，方案评分 ${recommended?.score || "--"}。`;
      const chart = echarts.getInstanceByDom($("#decisionForecastChart"));
      chart?.setOption({
        xAxis: { data: forecast.points.map((point) => point.timestamp.slice(11, 16)) },
        series: [
          { data: forecast.points.map((point) => point.level) },
          { data: forecast.points.map((point) => point.upper_bound) },
          { data: forecast.points.map((point) => point.lower_bound) },
        ],
      });
      renderSchemeComparison(dispatch.schemes, dispatch.recommended_scheme_id);
      renderRiskFactors(risk);
      renderDecisionLedger(meetings, tickets);
    } catch (error) {
      $("#decisionConclusion").textContent = `模型服务暂不可用：${error.message}`;
      toast(error.message, "!");
    } finally {
      if (refreshButton) refreshButton.disabled = false;
    }
  }

  async function hydrateInspection() {
    try {
      const response = await fetch("/api/inspections");
      if (!response.ok) throw new Error("巡检任务载入失败");
      const payload = await response.json();
      const task = payload.tasks.find((item) => item.state === "running") || payload.tasks[0];
      if (!task || !$("#inspectionTitle")) return;
      const stateNames = { planned: "待派发", assigned: "已派发", running: "执行中", paused: "已暂停", reviewing: "待复核", completed: "已完成", cancelled: "已取消" };
      $("#inspectionState").textContent = stateNames[task.state] || task.state;
      $("#inspectionTitle").textContent = `${task.vehicle} · ${task.title}`;
      $("#inspectionRoute").textContent = `航线 ${task.route_code} · ${task.assignee}`;
      $("#inspectionProgress").textContent = `${task.progress}% 完成 · 缺陷 ${task.defect_count} 项`;
      const points = task.points.map((point) => {
        const done = point.status === "checked";
        const result = done ? point.finding : "等待到达检查点";
        const status = done ? (point.severity === "normal" ? "正常" : "已标记") : "待执行";
        return `<div class="patrol-point ${done ? "done" : ""}"><i></i><div><b>${point.name}</b><small>${result}</small></div><em>${status}</em></div>`;
      }).join("");
      $(".route-progress .patrol-point")?.parentElement.querySelectorAll(".patrol-point").forEach((node) => node.remove());
      $(".route-progress").insertAdjacentHTML("beforeend", points);
    } catch (error) {
      toast(error.message, "!");
    }
  }

  async function hydrateDispatch(scenario = "moderate") {
    if (!$("#dispatchPeak")) return;
    try {
      const [forecast, dispatch] = await Promise.all([
        fetchJson(`/api/forecast?scenario=${scenario}&hours=24`),
        fetchJson(`/api/dispatch/schemes?scenario=${scenario}&hours=24`),
      ]);
      if (!$("#dispatchPeak")) return;
      const recommended = dispatch.schemes.find((item) => item.scheme_id === dispatch.recommended_scheme_id);
      $("#dispatchPeak").innerHTML = `${forecast.summary.peak_inflow.toFixed(1)} <em>m³/s</em>`;
      $("#dispatchPeakTime").textContent = `预计第 ${forecast.summary.peak_hour} 小时到达 · 可信度 ${forecast.summary.confidence}%`;
      $("#dispatchLevel").innerHTML = `${forecast.current.level.toFixed(2)}<em>m</em>`;
      $("#dispatchRain").innerHTML = `${forecast.summary.total_rainfall.toFixed(1)}<em>mm</em>`;
      $("#dispatchRecommended").textContent = `${recommended.name} · 评分 ${recommended.score}`;
      const actions = [];
      let previous = null;
      for (const step of recommended.steps) {
        if (!previous || Math.max(...step.gate_openings.map((value, index) => Math.abs(value - previous[index]))) >= 5) {
          actions.push(step);
        }
        previous = step.gate_openings;
        if (actions.length >= 4) break;
      }
      $("#dispatchSteps").innerHTML = actions.map((step, index) => `<div class="plan-step"><i>${String(index + 1).padStart(2, "0")}</i><div><b>第 ${step.hour} 小时调整闸门</b><small>${step.gate_openings.map((value, gate) => `G0${gate + 1} ${value}%`).join(" / ")}</small></div><em>预计 ${step.outflow.toFixed(1)}m³/s</em></div>`).join("");
      const chart = echarts.getInstanceByDom($("#dispatchChart"));
      chart?.setOption({
        xAxis: { data: recommended.steps.map((step) => `${step.hour}h`) },
        series: [
          { data: recommended.steps.map((step) => step.inflow) },
          { data: recommended.steps.map((step) => step.outflow) },
        ],
      });
      state.decision.recommendedScheme = recommended;
    } catch (error) {
      $("#dispatchPeakTime").textContent = `数据载入失败：${error.message}`;
    }
  }

  async function hydrateHydrology(showForecast = false) {
    if (!$("#hydroStationRows")) return;
    try {
      const [stations, quality, forecast] = await Promise.all([
        fetchJson("/api/stations"), fetchJson("/api/data-quality"),
        showForecast ? fetchJson("/api/forecast?scenario=moderate&hours=24") : Promise.resolve(null),
      ]);
      $("#hydroQuality").textContent = `${quality.score.toFixed(1)}分`;
      $("#hydroStationRows").innerHTML = stations.stations.map((item) => {
        const primary = item.water_level != null ? `水位 ${item.water_level.toFixed(2)}m` : `累计雨量 ${(item.rainfall || 0).toFixed(1)}mm`;
        const flow = item.flow != null ? item.flow.toFixed(1) : "—";
        const trend = item.trend > 0 ? `↑ ${item.trend.toFixed(2)}` : item.trend < 0 ? `↓ ${Math.abs(item.trend).toFixed(2)}` : "稳定";
        return `<div class="hydro-row"><span><b>${escapeText(item.station_name)}</b><small>${primary} · 质量 ${item.quality}</small></span><strong>${flow}</strong><em>${trend}</em></div>`;
      }).join("");
      if (forecast) {
        const chart = echarts.getInstanceByDom($("#hydrologyChart"));
        chart?.setOption({
          xAxis: { data: forecast.points.map((item) => item.timestamp.slice(11, 16)) },
          series: [{ data: forecast.points.map((item) => item.rainfall) }],
        });
        toast(`已载入未来 24 小时预报，累计降雨 ${forecast.summary.total_rainfall}mm`);
      }
    } catch (error) {
      $("#hydroStationRows").innerHTML = `<div class="decision-empty">测站数据载入失败：${escapeText(error.message)}</div>`;
    }
  }

  async function showInspectionDefects(button) {
    button.disabled = true;
    try {
      const payload = await fetchJson("/api/inspections");
      const defects = payload.tasks.flatMap((task) => task.points
        .filter((point) => point.severity !== "normal")
        .map((point) => ({ ...point, task_id: task.task_id, task_title: task.title })));
      const rows = defects.map((item) => `<div class="api-data-row"><span><b>${escapeText(item.name)}</b><small>${escapeText(item.task_id)} · ${escapeText(item.asset_id)}</small></span><strong>${escapeText(item.severity)}</strong><em>${escapeText(item.finding || "待复核")}</em></div>`).join("");
      showApiPanel("巡检缺陷台账", `<div class="api-kpis"><div><small>巡检任务</small><b>${payload.summary.total}</b><span>执行中 ${payload.summary.running}</span></div><div><small>累计缺陷</small><b>${payload.summary.defects}</b><span>检查点自动汇总</span></div><div><small>平均进度</small><b>${payload.summary.average_progress}%</b><span>超期 ${payload.summary.overdue}</span></div></div><div class="api-section-title">缺陷明细</div><div class="api-data-list">${rows || '<div class="decision-empty">暂无巡检缺陷</div>'}</div>`);
    } catch (error) { toast(error.message, "!"); }
    finally { button.disabled = false; }
  }

  async function createPatrolTask() {
    const payload = {
      title: "溢洪设施班前专项检查", route_code: `LJ-LIN-${Date.now().toString().slice(-6)}`,
      assignee: "巡检二班", vehicle: "UAV-05", priority: "high", duration_minutes: 75,
      points: [
        { name: "G01 启闭机", asset_id: "G01", method: "红外测温+声纹" },
        { name: "G03 工作闸门", asset_id: "G03", method: "可见光+振动" },
        { name: "溢洪道消力池", asset_id: "SPILL-01", method: "倾斜摄影" },
      ],
    };
    const response = await fetch("/api/inspections", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.message || "巡检任务创建失败");
    toast(`巡检任务 ${result.task_id} 已创建`);
    await hydrateInspection();
  }

  function showApiPanel(title, content) {
    let dialog = $("#apiPanelDialog");
    if (!dialog) {
      dialog = document.createElement("dialog");
      dialog.id = "apiPanelDialog";
      dialog.className = "api-panel-dialog";
      document.body.appendChild(dialog);
      dialog.addEventListener("click", (event) => {
        if (event.target === dialog || event.target.closest("[data-close-api-panel]")) dialog.close();
      });
    }
    dialog.innerHTML = `<div class="api-panel-shell"><header><div><small>综合运营业务接口</small><h3>${escapeText(title)}</h3></div><button data-close-api-panel>×</button></header><div class="api-panel-content">${content}</div></div>`;
    dialog.showModal();
  }

  async function hydrateOperations() {
    if (!$("#operationHealth")) return;
    try {
      const [overview, incidents] = await Promise.all([
        fetchJson("/api/operations/overview"),
        fetchJson("/api/incidents/dashboard"),
      ]);
      if (!$("#operationHealth")) return;
      $("#operationHealth").textContent = overview.asset_summary.average_health.toFixed(1);
      $("#operationAssetCount").textContent = `关键资产 ${overview.asset_summary.listed_key_assets} 项 · 总台账 ${overview.asset_summary.asset_count} 项`;
      $("#maintenanceCount").textContent = overview.maintenance_summary.candidate_count;
      $("#maintenanceHours").textContent = `前五项预计 ${overview.maintenance_summary.planned_labor_hours} 工时`;
      $("#operationOrderSummary").innerHTML = `<b>${overview.work_orders.total}</b> 项 · 超期 ${overview.work_orders.overdue}`;
      const statusName = { pending: "待接单", accepted: "已接单", processing: "处理中", reviewing: "复核中", completed: "已完成", closed: "已关闭" };
      $("#operationOrders").innerHTML = overview.work_orders.items.slice(0, 3).map((order) => `<div class="order"><div><b>${escapeText(order.title)}</b><small>${escapeText(order.asset_id)} · ${escapeText(order.team)}</small></div><em>${statusName[order.status] || order.status}</em><time>截止 ${order.due_at.slice(5, 16).replace("T", " ")}</time></div>`).join("");
      const pendingOrders = overview.work_orders.total - (overview.work_orders.status_counts.completed || 0) - (overview.work_orders.status_counts.closed || 0);
      const metrics = [
        ["巡检任务", overview.inspections.active], ["巡检缺陷", overview.inspections.defects],
        ["活动事件", incidents.summary.active], ["超时步骤", incidents.summary.overdue_actions],
        ["待处理工单", pendingOrders], ["超期工单", overview.work_orders.overdue],
      ];
      $("#operationMetrics").innerHTML = metrics.map((item) => `<div class="sensor-cell"><b>${item[1]}</b><small>${item[0]}</small></div>`).join("");
      $("#incidentSummary").textContent = `平均处置进度 ${incidents.summary.average_progress}%`;
    } catch (error) {
      $("#incidentSummary").textContent = `运营接口异常：${error.message}`;
    }
  }

  async function showSupplyDashboard(button) {
    button.disabled = true;
    try {
      const dashboard = await fetchJson("/api/supply/dashboard?days=7");
      const plan = dashboard.today_plan;
      const rows = plan.allocations.map((item) => `<div class="api-data-row"><span><b>${escapeText(item.user_name)}</b><small>${item.category} · 需求 ${item.demand} 万m³</small></span><strong>${item.allocated}</strong><em>${item.guarantee_rate}%</em></div>`).join("");
      const scenarios = dashboard.scenario_comparison.scenarios.map((item) => `<div class="api-stat"><small>${item.scenario}</small><b>${item.guarantee_rate}%</b><span>缺水 ${item.shortage} 万m³</span></div>`).join("");
      showApiPanel("供水调度计划", `<div class="api-kpis"><div><small>七日平均需水</small><b>${dashboard.forecast.average_daily_demand}</b><span>万m³/日</span></div><div><small>今日供水保障率</small><b>${plan.summary.guarantee_rate}%</b><span>输水效率 ${plan.summary.conveyance_efficiency}%</span></div><div><small>今日计划下泄</small><b>${plan.summary.gross_release}</b><span>万m³</span></div></div><p class="api-recommendation">${escapeText(dashboard.recommendation)}</p><div class="api-section-title">用水户分配结果</div><div class="api-data-list">${rows}</div><div class="api-section-title">情景方案对比</div><div class="api-stat-grid">${scenarios}</div>`);
    } catch (error) { toast(error.message, "!"); }
    finally { button.disabled = false; }
  }

  async function showShiftHandover(button) {
    button.disabled = true;
    try {
      const handover = await fetchJson("/api/operations/shift-handover?outgoing=运行甲值&incoming=运行乙值");
      const pending = handover.pending_items.slice(0, 8).map((item) => `<div class="api-data-row"><span><b>${escapeText(item.title)}</b><small>${escapeText(item.id)} · ${escapeText(item.owner)}</small></span><strong>${escapeText(item.status)}</strong><em>${escapeText(item.deadline)}</em></div>`).join("");
      const checks = handover.confirmations.map((item) => `<label class="api-check"><input type="checkbox"><span>${escapeText(item.label)}</span>${item.required ? "<em>必核</em>" : ""}</label>`).join("");
      showApiPanel("交接班摘要", `<div class="api-handover-head"><b>${escapeText(handover.outgoing)}</b><i>→</i><b>${escapeText(handover.incoming)}</b><span>${escapeText(handover.handover_id)}</span></div><p class="api-recommendation">${escapeText(handover.operating_summary)}</p><div class="api-section-title">未闭环事项 ${handover.pending_count} 项</div><div class="api-data-list">${pending || '<div class="decision-empty">暂无未闭环事项</div>'}</div><div class="api-section-title">接班确认清单</div><div class="api-check-list">${checks}</div>`);
    } catch (error) { toast(error.message, "!"); }
    finally { button.disabled = false; }
  }

  function bindModuleActions() {
    $$("[data-action]", $("#moduleContent")).forEach((btn) => btn.addEventListener("click", () => {
      const messages = {
        "dispatch-report": "调度简报已生成，等待复核签发",
        "run-scheme": "方案 A3 已进入 24 小时演算队列",
        "new-order": "运维工单编辑器已打开",
        "export-hydro": "水雨情报表已按当前时段生成",
        "patrol-task": "新建巡检任务已加入任务队列",
        "take-control": "已接管 UAV-03 第一视角",
        "meeting-record": "会商纪要已生成并进入签发清单",
      };
      if (btn.dataset.action === "refresh-decision") {
        hydrateDecision();
        return;
      }
      if (btn.dataset.action === "dispatch-live") {
        hydrateDispatch("moderate"); toast("已切换实时调度边界"); return;
      }
      if (btn.dataset.action === "dispatch-simulation" || btn.dataset.action === "run-scheme") {
        hydrateDispatch("heavy"); toast("正在按大雨场景重新推演"); return;
      }
      if (btn.dataset.action === "dispatch-report") {
        fetchJson("/api/reports/operations?scenario=moderate").then((report) => {
          showApiPanel("防洪调度简报", `<p class="api-recommendation">${escapeText(report.headline)}</p><div class="api-section-title">运行关注</div><div class="api-data-list">${report.concerns.map((item) => `<div class="api-data-row"><span><b>${escapeText(item)}</b></span><strong>关注</strong><em>${report.report_date}</em></div>`).join("")}</div>`);
        }).catch((error) => toast(error.message, "!"));
        return;
      }
      if (btn.dataset.action === "hydro-live") { hydrateHydrology(false); toast("已刷新实时水雨情"); return; }
      if (btn.dataset.action === "hydro-forecast") { hydrateHydrology(true); return; }
      if (btn.dataset.action === "inspection-live") { hydrateInspection(); toast("巡检任务已刷新"); return; }
      if (btn.dataset.action === "inspection-defects") { showInspectionDefects(btn); return; }
      if (btn.dataset.action === "meeting-record") {
        const names = { light: "小雨", moderate: "中雨", heavy: "大雨", extreme: "极端降雨" };
        $("#meetingScenario").textContent = names[state.decision.scenario] || state.decision.scenario;
        $("#meetingScheme").textContent = state.decision.recommendedScheme?.name || "等待演算";
        $("#meetingDialog").showModal();
        return;
      }
      if (btn.dataset.action === "export-hydro") {
        window.location.assign("/api/export/hydrology.csv");
      }
      if (btn.dataset.action === "patrol-task") {
        btn.disabled = true;
        createPatrolTask().catch((error) => toast(error.message, "!")).finally(() => { btn.disabled = false; });
        return;
      }
      if (btn.dataset.action === "load-supply") {
        showSupplyDashboard(btn);
        return;
      }
      if (btn.dataset.action === "shift-handover") {
        showShiftHandover(btn);
        return;
      }
      toast(messages[btn.dataset.action] || "操作已完成");
      btn.classList.add("active");
      setTimeout(() => btn.classList.remove("active"), 1000);
    }));
  }

  function showPage(page, updateHash = true) {
    if (!pageNames[page]) page = "overview";
    const renderId = ++moduleRenderId;
    $$(".nav-tabs button").forEach((b) => b.classList.toggle("active", b.dataset.page === page));
    document.title = `${pageNames[page]} · 澜境水利数字孪生`;
    if (updateHash) history.pushState({ page }, "", page === "overview" ? "#overview" : `#${page}`);
    const module = $("#modulePage");
    moduleCharts.forEach((c) => c.dispose());
    moduleCharts = [];
    if (page === "overview") {
      module.classList.remove("open");
      return;
    }
    $(".module-loading", module).classList.add("show");
    module.classList.add("open");
    setTimeout(() => {
      if (renderId !== moduleRenderId) return;
      $("#moduleContent").innerHTML = templates[page]();
      $(".module-loading", module).classList.remove("show");
      initModuleCharts(page);
      bindModuleActions();
      if (page === "decision") {
        $("#scenarioSelect").addEventListener("change", hydrateDecision);
        hydrateDecision();
      }
      if (page === "inspection") hydrateInspection();
      if (page === "engineering") hydrateOperations();
      if (page === "dispatch") hydrateDispatch();
      if (page === "hydrology") hydrateHydrology();
    }, 170);
  }

  // ---------- Data binding ----------
  function renderGates() {
    const rows = state.gates.map((opening, i) => {
      const flow = opening ? (opening * (1.98 + i * .08)).toFixed(1) : "0.0";
      return `<div class="gate-row ${opening === 0 ? "closed" : ""}">
        <span>G0${i + 1}</span>
        <span class="opening"><i><b style="width:${opening}%"></b></i><em>${opening}%</em></span>
        <span>${flow} <em>m³/s</em></span>
      </div>`;
    }).join("");
    $("#gateRows").innerHTML = rows;
    const total = state.gates.reduce((sum, v, i) => sum + (v ? v * (1.98 + i * .08) : 0), 0);
    $("#gateTotal").innerHTML = `${total.toFixed(1)} <em>m³/s</em>`;
    gateMeshes.forEach((gate, i) => {
      gate.position.y = gate.userData.baseY + state.gates[i] * .035;
      flowMeshes[i].scale.x = state.gates[i] / 100;
    });
  }

  async function fetchTelemetry() {
    try {
      const response = await fetch("/api/telemetry");
      const data = await response.json();
      state.telemetry = data;
      $("#upstream").textContent = data.upstream.toFixed(2);
      $("#sceneLevel").innerHTML = `${data.upstream.toFixed(2)}<em>m</em>`;
      $("#inflow").textContent = Math.round(data.inflow);
      $("#outflow").textContent = Math.round(data.outflow);
      $("#storage").textContent = data.storage.toFixed(2);
      $("#rainValue").textContent = data.rain.toFixed(1);
      $("#updateTime").textContent = new Date(data.timestamp).toLocaleTimeString("zh-CN", { hour12: false });
    } catch {
      $("#updateTime").textContent = "连接重试中";
    }
  }

  async function loadAlerts(filter = "all") {
    try {
      const url = filter === "pending" ? "/api/alerts?handled=false" : "/api/alerts";
      const alerts = await fetchJson(url);
      $("#alarmList").innerHTML = alerts.map((a) => `<div class="alarm-item ${a.handled ? "handled" : ""}">
        <i>${a.handled ? "✓" : "!"}</i>
        <div><b>${escapeText(a.source)}</b><small>${escapeText(a.title)}</small></div><time>${new Date(a.occurred_at).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false })}</time>
        ${a.handled ? "" : `<button data-ack-alert="${a.alert_id}">处置</button>`}
      </div>`).join("") || '<div class="decision-empty">当前筛选条件下没有事件</div>';
      $$("[data-ack-alert]", $("#alarmList")).forEach((button) => button.addEventListener("click", async () => {
        button.disabled = true;
        try {
          await fetchJson(`/api/alerts/${button.dataset.ackAlert}/acknowledge`, {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ operator: "运行值班员" }),
          });
          toast("告警已确认并写入审计记录");
          await loadAlerts(filter);
        } catch (error) { toast(error.message, "!"); button.disabled = false; }
      }));
      const pending = alerts.filter((item) => !item.handled).length;
      const allButton = $('[data-alert-filter="all"]');
      const pendingButton = $('[data-alert-filter="pending"]');
      if (allButton) allButton.textContent = `全部 ${filter === "all" ? alerts.length : ""}`.trim();
      if (pendingButton) pendingButton.textContent = `待处置 ${pending}`;
    } catch {
      $("#alarmList").innerHTML = '<div class="alarm-item"><i>!</i><div><b>事件服务暂离线</b><small>等待自动重连</small></div></div>';
    }
  }

  async function sendCommand(payload) {
    const response = await fetch("/api/command", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.message || "指令提交失败");
    return result;
  }

  async function executeCommand(payload) {
    const submitted = await sendCommand(payload);
    const commandId = submitted.command_id;
    let result = submitted;
    for (const nextState of ["approved", "executing", "completed"]) {
      result = await fetchJson(`/api/commands/${commandId}/transition`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ state: nextState, operator: "运行值班员" }),
      });
    }
    return result;
  }

  renderGates();
  fetchTelemetry();
  loadAlerts();
  setInterval(fetchTelemetry, 5000);
  updateClock();
  setInterval(updateClock, 1000);

  // ---------- Interaction ----------
  $$(".nav-tabs button").forEach((btn) => btn.addEventListener("click", () => showPage(btn.dataset.page)));
  window.addEventListener("popstate", () => showPage(location.hash.slice(1) || "overview", false));
  $$("[data-alert-filter]").forEach((button) => button.addEventListener("click", () => {
    $$("[data-alert-filter]").forEach((item) => item.classList.remove("active"));
    button.classList.add("active");
    loadAlerts(button.dataset.alertFilter);
  }));
  $("#trendDetailBtn").addEventListener("click", async () => {
    try {
      const forecast = await fetchJson("/api/forecast?scenario=moderate&hours=24");
      const rows = forecast.points.slice(0, 12).map((item) => `<div class="api-data-row"><span><b>${item.timestamp.slice(11, 16)}</b><small>预报降雨 ${item.rainfall.toFixed(1)}mm</small></span><strong>${item.level.toFixed(2)}m</strong><em>${item.inflow.toFixed(1)}m³/s</em></div>`).join("");
      showApiPanel("24小时水位流量详情", `<div class="api-kpis"><div><small>累计降雨</small><b>${forecast.summary.total_rainfall}</b><span>mm</span></div><div><small>预报洪峰</small><b>${forecast.summary.peak_inflow}</b><span>m³/s</span></div><div><small>最高水位</small><b>${forecast.summary.peak_level}</b><span>m</span></div></div><div class="api-section-title">逐时预报过程</div><div class="api-data-list">${rows}</div>`);
    } catch (error) { toast(error.message, "!"); }
  });

  $$(".mode-switch button").forEach((btn) => btn.addEventListener("click", () => {
    $$(".mode-switch button").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    state.mode = btn.dataset.mode;
    const night = state.mode === "night";
    const rain = state.mode === "rain";
    scene.background.set(night ? 0x020b14 : rain ? 0x10252a : 0x0b242b);
    scene.fog.color.copy(scene.background);
    hemi.intensity = night ? .22 : rain ? .65 : 1.15;
    sun.intensity = night ? .16 : rain ? .7 : 2.3;
    renderer.toneMappingExposure = night ? .62 : rain ? .78 : 1.05;
    groups.rain.visible = rain;
    state.layers.rain = rain;
    $('[data-layer="rain"]').classList.toggle("active", rain);
    toast(night ? "夜间巡检光照已启用" : rain ? "已载入实时降雨仿真" : "已恢复实景融合光照");
  }));

  $$("[data-layer]").forEach((btn) => btn.addEventListener("click", () => {
    const key = btn.dataset.layer;
    state.layers[key] = !state.layers[key];
    btn.classList.toggle("active", state.layers[key]);
    if (groups[key]) groups[key].visible = state.layers[key];
    if (key === "flow") groups.flow.visible = state.layers.flow;
    toast(`${btn.textContent.trim()}图层已${state.layers[key] ? "开启" : "关闭"}`);
  }));
  groups.flow.visible = false;

  $$(".station").forEach((btn) => btn.addEventListener("click", () => {
    $$(".station").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    const presets = {
      dam: { target: [20, 2, 0], distance: 49, yaw: -.78, pitch: .34 },
      gate: { target: [28, 1, 10], distance: 38, yaw: -.75, pitch: .3 },
      pump: { target: [-5, 2, -27], distance: 34, yaw: .72, pitch: .38 },
    };
    const p = presets[btn.dataset.focus];
    state.target.set(...p.target); state.distance = p.distance; state.yaw = p.yaw; state.pitch = p.pitch;
    toast(`视角已定位：${$("b", btn).textContent}`);
  }));

  $("#resetView").addEventListener("click", () => {
    state.target.set(0, 0, 0); state.distance = 92; state.yaw = 0; state.pitch = .42; state.patrol = false;
    $("#patrolBtn").classList.remove("active");
  });
  $("#patrolBtn").addEventListener("click", async () => {
    state.patrol = !state.patrol;
    $("#patrolBtn").classList.toggle("active", state.patrol);
    if (state.patrol) {
      state.target.set(6, 1, 0); state.distance = 76; state.pitch = .38;
      await sendCommand({ type: "patrol", enabled: true }).catch(() => null);
      toast("自动巡航已启动");
    } else toast("自动巡航已暂停");
  });
  $("#measureBtn").addEventListener("click", () => toast("测距：坝轴线全长 286.4 m", "⌁"));
  $$("[data-zoom]").forEach((btn) => btn.addEventListener("click", () => {
    state.distance = clamp(state.distance + (btn.dataset.zoom === "in" ? -12 : 12), 34, 145);
  }));

  $("#fullscreenBtn").addEventListener("click", () => {
    if (!document.fullscreenElement) document.documentElement.requestFullscreen?.();
    else document.exitFullscreen?.();
  });

  const dialog = $("#controlDialog");
  const meetingDialog = $("#meetingDialog");
  $("#gateControlBtn").addEventListener("click", () => dialog.showModal());
  $("#openingRange").addEventListener("input", (e) => {
    const v = +e.target.value;
    $("#openingOutput").textContent = `${v}%`;
    $("#estimatedFlow").textContent = `${(v * 2.08).toFixed(1)} m³/s`;
  });
  $("#gateSelect").addEventListener("change", (e) => {
    const v = state.gates[+e.target.value];
    $("#openingRange").value = v;
    $("#openingOutput").textContent = `${v}%`;
    $("#estimatedFlow").textContent = `${(v * 2.08).toFixed(1)} m³/s`;
  });
  $("#confirmGate").addEventListener("click", async () => {
    const gate = +$("#gateSelect").value;
    const opening = +$("#openingRange").value;
    try {
      const result = await executeCommand({ type: "gate", gate, opening });
      state.gates[gate] = result.device?.opening ?? opening;
      renderGates();
      groups.flow.visible = true;
      state.layers.flow = true;
      $('[data-layer="flow"]').classList.add("active");
      dialog.close();
      toast(`${result.message} · G0${gate + 1} → ${opening}%`);
    } catch {
      toast("控制服务暂不可用", "!");
    }
  });
  $("#saveMeeting").addEventListener("click", async () => {
    const button = $("#saveMeeting");
    button.disabled = true;
    try {
      const meeting = await fetchJson("/api/meetings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: $("#meetingTitle").value,
          attendees: $("#meetingAttendees").value,
          conclusion: $("#meetingConclusion").value,
          scenario: state.decision.scenario,
          operator: "防洪值班长",
        }),
      });
      meetingDialog.close();
      $("#meetingConclusion").value = "";
      toast(`会商记录 ${meeting.meeting_id} 已保存，等待签发`);
      await refreshDecisionLedger();
    } catch (error) {
      toast(error.message, "!");
    } finally {
      button.disabled = false;
    }
  });
  $("#dispatchBtn").addEventListener("click", async () => {
    const schemes = ["汛期稳控方案 A", "生态下泄方案 B", "发电优先方案 C"];
    const next = schemes[(schemes.indexOf($("#dispatchBtn").dataset.current) + 1) % schemes.length];
    $("#dispatchBtn").dataset.current = next;
    $("#dispatchBtn").textContent = `${next} ▾`;
    await sendCommand({ type: "dispatch", scheme: next }).catch(() => null);
    toast(`已预载 ${next}`);
  });

  showPage(location.hash.slice(1) || "overview", false);
  setTimeout(() => $("#boot").classList.add("hide"), 1750);
})();
