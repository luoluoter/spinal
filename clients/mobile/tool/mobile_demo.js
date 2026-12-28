window.bodyMobileCanvas = true;
const phone = {
  id: 'mobile:this-device',
  name: '这台手机',
  kind: 'organ',
  state: 'configured',
};

const demoTopology = {
  topology: {components: [phone], links: []},
  devices: [],
  capability_organs: [],
};

document.querySelector('header a').remove();
document.querySelector('[aria-label="实时交换"]').hidden = true;
document.querySelector('#wiring').hidden = true;
scan.textContent = '定位手机';
scan.onclick = () => {
  fit();
  show(nodes.get(phone.id));
};

ingest(demoTopology);
status.textContent = '本地演示 · 这台手机';
fit();
show(nodes.get(phone.id));
const explanation = document.createElement('p');
explanation.textContent = '手机器官节点预览。屏幕、相机和麦克风调用尚未接入。';
inspector.after(explanation);

let mobileOrganId;
let spinalTopologyShown = false;
function showMobileOrgan(id, port) {
  mobileOrganId = id;
  ingest({topology:{},devices:[],capability_organs:[]});
  status.textContent = '等待脊髓同步';
  explanation.textContent = '手机器官已监听 · TCP ' + port;
  scan.hidden = true;
}

function showSpinalTopology(snapshot) {
  const currentSelection = selected?.id;
  const viewport = spinalTopologyShown ? {zoom, ox, oy} : null;
  ingest(snapshot);
  spinalTopologyShown = true;
  status.textContent = '已同步脊髓拓扑';
  explanation.textContent = '';
  scan.hidden = false;
  scan.textContent = '定位手机';
  const phoneHost = () => nodes.get('host:' + mobileOrganId);
  scan.onclick = () => { if (phoneHost()) show(phoneHost()); };
  if (currentSelection && nodes.has(currentSelection)) show(nodes.get(currentSelection));
  if (viewport) {
    ({zoom, ox, oy} = viewport);
    renderSoon();
  }
}

function markSpinalTopologyStale() {
  status.textContent = '脊髓同步已中断 · 显示上次拓扑';
}

function showMobileOrganError() {
  status.textContent = '手机器官启动失败';
}


function showSpinalMode() {
  demoTopology.topology.components = [];
  ingest(demoTopology);
  status.textContent = '脊髓模式 · 本地画布预览';
  scan.textContent = '适应画布';
  scan.onclick = fit;
  explanation.textContent = '设备发现和接入尚未开放。';
}

if (new URLSearchParams(location.search).get('mode') === 'spinal') {
  showSpinalMode();
}
