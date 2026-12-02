document.addEventListener('DOMContentLoaded', () => {
  let map = null;
  let markersLayer = null;
  let latestMapData = null;

  function ensureMap() {
    const mapEl = document.getElementById('map');
    if (!mapEl || mapEl.clientWidth === 0) return;
    if (!map) {
      map = L.map('map').setView([35.0, 105.0], 3);
      L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
        maxZoom: 19,
        attribution: '&copy; OpenStreetMap contributors'
      }).addTo(map);
      markersLayer = L.layerGroup().addTo(map);
    } else {
      map.invalidateSize();
    }
    if (latestMapData) renderMap(latestMapData);
  }

  // DOM Elements
  const profileName = document.getElementById('profileName');
  const profileBirthDate = document.getElementById('profileBirthDate');
  const profileBirthPlace = document.getElementById('profileBirthPlace');
  const profileBirthLat = document.getElementById('profileBirthLat');
  const profileBirthLon = document.getElementById('profileBirthLon');
  const saveProfileBtn = document.getElementById('saveProfileBtn');
  const profileStatus = document.getElementById('profileStatus');

  const milestoneTitle = document.getElementById('milestoneTitle');
  const milestoneCategory = document.getElementById('milestoneCategory');
  const milestoneStart = document.getElementById('milestoneStart');
  const milestoneEnd = document.getElementById('milestoneEnd');
  const milestoneDesc = document.getElementById('milestoneDesc');
  const addMilestoneBtn = document.getElementById('addMilestoneBtn');
  const milestonesList = document.getElementById('milestonesList');

  const personName = document.getElementById('personName');
  const personRelation = document.getElementById('personRelation');
  const personNotes = document.getElementById('personNotes');
  const addPersonBtn = document.getElementById('addPersonBtn');
  const personsList = document.getElementById('personsList');

  const folderPathInput = document.getElementById('folderPathInput');
  const scanBtn = document.getElementById('scanBtn');
  const uploadOssBtn = document.getElementById('uploadOssBtn');
  const scanStatus = document.getElementById('scanStatus');
  const timelineContainer = document.getElementById('timelineContainer');
  let editingMilestoneId = null;
  let editingPersonId = null;
  let editingEventId = null;
  let starLayoutMemory = {};

  // Starry Canvas
  const canvas = document.getElementById('starryCanvas');
  const ctx = canvas.getContext('2d');
  const tooltip = document.getElementById('starTooltip');

  // Drawn birth symbol only. Not a photograph of the user.
  let skyTime = 0;
  let skyField = null;
  let skyLoopId = 0;
  let skyHasBirth = false;
  let skyAlive = false;
  let skyDrag = null;
  let skyLayout = null;
  let lifeSamples = [];
  let suppressStarClick = false;

  let allPersons = [];
  let starNodes = []; // Store drawn star coordinates for hover interaction
  let latestProfile = null;
  let latestMilestones = [];
  let latestEvents = [];
  let latestAssets = [];
  let selectedStarKey = null;

  const CATEGORY_LABELS = {
    birth: '出生',
    growth: '成长',
    kindergarten: '幼儿园',
    school: '上学',
    university: '大学',
    study: '学习',
    friendship: '交友',
    work: '工作',
    family: '家庭',
    marriage: '结婚',
    child: '生子',
    parting: '离别',
    death: '生命终点',
    other: '其他'
  };
  const EMOTION_LABELS = {
    joy: '喜',
    anger: '怒',
    sorrow: '哀',
    delight: '乐',
    mixed: '五味杂陈',
    calm: '平静'
  };
  const TYPE_ORDER = { birth: 0, milestone: 1, event: 2, memory: 3, death: 4 };

  const eventTitle = document.getElementById('eventTitle');
  const eventCategory = document.getElementById('eventCategory');
  const eventDate = document.getElementById('eventDate');
  const eventEnd = document.getElementById('eventEnd');
  const eventEmotion = document.getElementById('eventEmotion');
  const eventPlace = document.getElementById('eventPlace');
  const eventSummary = document.getElementById('eventSummary');
  const eventInsight = document.getElementById('eventInsight');
  const addEventBtn = document.getElementById('addEventBtn');
  const eventPersonChoices = document.getElementById('eventPersonChoices');
  const eventStatus = document.getElementById('eventStatus');
  const eventsList = document.getElementById('eventsList');
  const profileDeathDate = document.getElementById('profileDeathDate');

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, (ch) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    }[ch]));
  }

  function parseLifeDate(value) {
    if (!value) return null;
    const datePart = String(value).trim().split(' ')[0].replace(/\./g, '-').replace(/:/g, '-');
    const full = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(datePart);
    if (full) {
      const year = Number(full[1]);
      const month = Number(full[2]);
      const day = Number(full[3]);
      const date = new Date(year, month - 1, day);
      if (date.getFullYear() !== year || date.getMonth() !== month - 1 || date.getDate() !== day) return null;
      return date;
    }
    return null;
  }

  function formatLifeDate(date) {
    const month = String(date.getMonth() + 1).padStart(2, '0');
    const day = String(date.getDate()).padStart(2, '0');
    return date.getFullYear() + '-' + month + '-' + day;
  }

  const accountForm = document.getElementById('accountForm');
  const registerBtn = document.getElementById('registerBtn');
  const logoutBtn = document.getElementById('logoutBtn');
  async function submitAccount(path) {
    const status = document.getElementById('accountStatus');
    const username = document.getElementById('accountName').value.trim();
    const password = document.getElementById('accountPassword').value;
    try {
      const res = await fetch(path, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: username, password: password })
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        status.textContent = data.detail || '没有进入';
        return;
      }
      status.textContent = '正在进入…';
      await loadAllData();
      if (document.getElementById('accountGate') && !document.getElementById('accountGate').hidden) {
        status.textContent = '登录后没有进入，请再试一次';
      }
    } catch (error) {
      status.textContent = '登录失败：' + error.message;
    }
  }
  if (accountForm) accountForm.addEventListener('submit', (event) => { event.preventDefault(); submitAccount('/api/login'); });
  if (registerBtn) registerBtn.addEventListener('click', () => submitAccount('/api/register'));
  if (logoutBtn) logoutBtn.addEventListener('click', async () => { await fetch('/api/logout', { method: 'POST' }); location.reload(); });

  function resizeCanvas() {
    renderStarrySky(latestProfile, latestMilestones, latestEvents, latestAssets);
  }
  window.addEventListener('resize', resizeCanvas);
  resizeCanvas();

  async function showShared(token) {
    const gate = document.getElementById('accountGate');
    const banner = document.getElementById('shareBanner');
    const res = await fetch('/api/shared/' + encodeURIComponent(token));
    const data = await res.json().catch(() => ({}));
    if (res.status === 401) {
      if (gate) { gate.hidden = false; gate.style.display = 'flex'; }
      const status = document.getElementById('accountStatus');
      if (status) status.textContent = data.detail || '请用被分享的账号登录后再看';
      return;
    }
    if (!res.ok) {
      if (banner) {
        banner.hidden = false;
        banner.textContent = data.detail || '这份分享不存在或已取消';
      }
      return;
    }
    if (gate) { gate.hidden = true; gate.style.display = 'none'; }
    const edit = document.getElementById('editProfileBtn');
    const logout = document.getElementById('logoutBtn');
    const search = document.getElementById('searchForm');
    if (edit) edit.hidden = true;
    if (logout) logout.hidden = true;
    if (search) search.hidden = true;
    if (banner) {
      const range = data.start_date || data.end_date ? (data.start_date || '起始') + ' ~ ' + (data.end_date || '现在') : '全部轨迹';
      banner.hidden = false;
      banner.textContent = '正在查看 ' + (data.owner_name || '某人') + ' 分享的轨迹（' + range + '）。只能看，不能改。';
    }
    renderStarrySky(data.profile, data.milestones, data.events, []);
  }

  async function loadAllData() {
    try {
      const shareToken = new URLSearchParams(location.search).get('share');
      if (shareToken) {
        await showShared(shareToken);
        return;
      }
      const meRes = await fetch('/api/me');
      const me = await meRes.json();
      const gate = document.getElementById('accountGate');
      if (!me) {
        if (gate) {
          gate.hidden = false;
          gate.style.display = 'flex';
        }
        return;
      }
      if (gate) {
        gate.hidden = true;
        gate.style.display = 'none';
      }
      const status = document.getElementById('accountStatus');
      if (status) status.textContent = '';
      const adminPanel = document.getElementById('adminPanel');
      if (adminPanel) adminPanel.hidden = !me.is_admin;
      if (me.is_admin) loadUsers();
      // 1. Load Profile
      const pRes = await fetch('/api/profile');
      const profile = await pRes.json();
      if (profile) {
        profileName.value = profile.name || '';
        profileBirthDate.value = profile.birth_date || '';
        profileBirthPlace.value = profile.birth_place || '';
        profileBirthLat.value = profile.birth_lat ?? '';
        profileBirthLon.value = profile.birth_lon ?? '';
        profileDeathDate.value = profile.death_date || '';
      } else {
        profileName.value = '';
        profileBirthDate.value = '';
        profileBirthPlace.value = '';
        profileBirthLat.value = '';
        profileBirthLon.value = '';
        profileDeathDate.value = '';
      }
      renderUserChip(profile);

      const asList = (value) => Array.isArray(value) ? value : [];

      // 2. Load Milestones
      const mRes = await fetch('/api/milestones');
      const milestones = asList(await mRes.json());
      renderMilestones(milestones);

      // 3. Load Persons
      const persRes = await fetch('/api/persons');
      allPersons = asList(await persRes.json());
      renderPersons(allPersons);

      // 4. Load life events
      const eventRes = await fetch('/api/events');
      const lifeEvents = asList(await eventRes.json());
      renderEvents(lifeEvents);

      try {
        const starRes = await fetch('/api/stars');
        if (starRes.ok) {
          const savedStars = await starRes.json();
          if (savedStars && !Array.isArray(savedStars)) starLayoutMemory = savedStars;
        }
      } catch (error) {}

      renderStarrySky(profile, milestones, lifeEvents, []);

      try {
        const assetsRes = await fetch('/api/assets');
        const assets = asList(await assetsRes.json());
        renderTimeline(assets);
        const mapRes = await fetch('/api/map');
        const mapData = await mapRes.json();
        renderMap(mapData);
        renderStarrySky(profile, milestones, lifeEvents, assets);
      } catch (error) {
        console.error('Failed to load media:', error);
      }

    } catch (err) {
      console.error('Failed to load data:', err);
    }
  }

  // Profile Save
  saveProfileBtn.addEventListener('click', async () => {
    try {
      const res = await fetch('/api/profile', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: profileName.value,
          birth_date: profileBirthDate.value,
          birth_place: profileBirthPlace.value,
          birth_lat: profileBirthLat.value ? parseFloat(profileBirthLat.value) : null,
          birth_lon: profileBirthLon.value ? parseFloat(profileBirthLon.value) : null,
          death_date: profileDeathDate.value || null
        })
      });
      if (res.ok) {
        profileStatus.textContent = '个人档案与生命起点保存成功！';
        loadAllData();
      }
    } catch (err) {
      profileStatus.textContent = '保存失败: ' + err.message;
    }
  });

  // Milestone Add
  addMilestoneBtn.addEventListener('click', async () => {
    if (!milestoneTitle.value || !milestoneStart.value) {
      alert('请填写阶段名称和开始日期');
      return;
    }
    try {
      const res = await fetch(editingMilestoneId ? '/api/milestones/' + editingMilestoneId : '/api/milestones', {
        method: editingMilestoneId ? 'PUT' : 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title: milestoneTitle.value,
          category: milestoneCategory.value,
          start_date: milestoneStart.value,
          end_date: milestoneEnd.value || null,
          description: milestoneDesc.value || null
        })
      });
      if (res.ok) {
        milestoneTitle.value = '';
        milestoneStart.value = '';
        milestoneEnd.value = '';
        milestoneDesc.value = '';
        editingMilestoneId = null;
        addMilestoneBtn.textContent = '添加阶段';
        loadAllData();
      }
    } catch (err) {
      alert('添加里程碑失败: ' + err.message);
    }
  });

  function renderMilestones(milestones) {
    if (!milestones || milestones.length === 0) {
      milestonesList.innerHTML = '<span style="color: var(--text-secondary);">暂无设定的人生成长阶段。</span>';
      return;
    }
    let html = '<strong>已设定的生命里程碑：</strong>';
    milestones.forEach(m => {
      html += `<div class="event-row"><div><span class="tag-pill">${escapeHtml(m.title)}</span>
        <div class="event-meta">${escapeHtml(m.start_date)} ~ ${escapeHtml(m.end_date || '至今')}${m.description ? ' · ' + escapeHtml(m.description) : ''}</div></div>
        <div class="row-actions"><button type="button" data-edit-milestone="${m.id}">修改</button>
        <button type="button" data-delete-milestone="${m.id}">删除</button></div></div>`;
    });
    milestonesList.innerHTML = html;
  }

  // Person Add
  addPersonBtn.addEventListener('click', async () => {
    if (!personName.value) {
      alert('请填写姓名');
      return;
    }
    try {
      const res = await fetch(editingPersonId ? '/api/persons/' + editingPersonId : '/api/persons', {
        method: editingPersonId ? 'PUT' : 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: personName.value,
          relation_type: personRelation.value,
          notes: personNotes.value || null
        })
      });
      if (res.ok) {
        personName.value = '';
        personNotes.value = '';
        editingPersonId = null;
        addPersonBtn.textContent = '添加';
        loadAllData();
      }
    } catch (err) {
      alert('添加人物失败: ' + err.message);
    }
  });

  function renderPersons(persons) {
    if (!persons || persons.length === 0) {
      personsList.innerHTML = '<span style="color: var(--text-secondary);">暂无关联的亲友和同行者。</span>';
      renderEventPersonChoices([]);
      return;
    }
    let html = '<strong>同行的亲友网络：</strong>';
    persons.forEach(p => {
      html += `<div class="event-row"><div><strong>${escapeHtml(p.name)}</strong> <span class="tag-pill">${escapeHtml(p.relation_type)}</span>
        <div class="event-meta">${escapeHtml(p.notes || '')}</div></div>
        <div class="row-actions"><button type="button" data-edit-person="${p.id}">修改</button>
        <button type="button" data-delete-person="${p.id}">删除</button></div></div>`;
    });
    personsList.innerHTML = html;
    renderEventPersonChoices(persons);
  }

  function renderEventPersonChoices(persons) {
    if (!eventPersonChoices) return;
    if (!persons || persons.length === 0) {
      eventPersonChoices.innerHTML = '<span class="hint">还没有亲友。下面加上之后，就可以把他们写进某一段经历。</span>';
      return;
    }
    eventPersonChoices.innerHTML = persons.map((person) => (
      `<label class="check-pill"><input type="checkbox" value="${person.id}"> ${escapeHtml(person.name)}（${escapeHtml(person.relation_type)}）</label>`
    )).join('');
  }

  function renderEvents(events) {
    if (!eventsList) return;
    if (!events || events.length === 0) {
      eventsList.innerHTML = '<span class="hint">还没有记下的经历。从出生、上学、交友、工作、结婚或生子开始都可以。</span>';
      return;
    }
    eventsList.innerHTML = events.map((event) => {
      const emotion = event.emotion && event.emotion !== 'unspecified' ? (EMOTION_LABELS[event.emotion] || '未记录') : '未记录';
      const people = (event.persons || []).map((person) => escapeHtml(person.name)).join('、');
      const range = escapeHtml(event.event_date) + (event.end_date ? ' ~ ' + escapeHtml(event.end_date) : '');
      return `<div class="event-row">
        <div>
          <strong>${escapeHtml(event.title)}</strong>
          <span class="tag-pill">${escapeHtml(CATEGORY_LABELS[event.category] || event.category)}</span>
          <div class="event-meta">${range} · 心情${emotion === '未记录' ? '未记录' : '：' + escapeHtml(emotion)}${people ? ' · ' + people : ''}</div>
        </div>
        <div class="row-actions"><button type="button" data-edit-event="${event.id}">修改</button>
        <button type="button" data-delete-event="${event.id}">撤回</button></div>
      </div>`;
    }).join('');
  }

  addEventBtn.addEventListener('click', async () => {
    if (!eventTitle.value.trim() || !eventDate.value) {
      alert('请填写经历名称和日期');
      return;
    }
    const personIds = [...eventPersonChoices.querySelectorAll('input:checked')].map((input) => parseInt(input.value, 10));
    try {
      const res = await fetch(editingEventId ? '/api/events/' + editingEventId : '/api/events', {
        method: editingEventId ? 'PUT' : 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title: eventTitle.value.trim(),
          category: eventCategory.value,
          event_date: eventDate.value,
          end_date: eventEnd.value || null,
          summary: eventSummary.value.trim() || null,
          emotion: eventEmotion.value,
          insight: eventInsight.value.trim() || null,
          place_name: eventPlace.value.trim() || null,
          person_ids: personIds
        })
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        eventStatus.textContent = '没有记下：' + (data.detail || res.status);
        return;
      }
      eventTitle.value = '';
      eventDate.value = '';
      eventEnd.value = '';
      eventSummary.value = '';
      eventInsight.value = '';
      eventPlace.value = '';
      eventEmotion.value = 'unspecified';
      eventStatus.textContent = editingEventId ? '已改好。' : '已放到星空上。';
      editingEventId = null;
      addEventBtn.textContent = '放到星空上';
      if (data.id) selectedStarKey = 'event-' + data.id;
      loadAllData();
    } catch (err) {
      eventStatus.textContent = '没有记下：' + err.message;
    }
  });

  eventsList.addEventListener('click', async (event) => {
    const button = event.target.closest('[data-delete-event]');
    if (!button) return;
    if (!confirm('撤回这段经历？它会从星空上消失，照片和视频原文件不会被改动。')) return;
    try {
      const res = await fetch('/api/events/' + button.dataset.deleteEvent, { method: 'DELETE' });
      if (res.ok) {
        if (selectedStarKey === 'event-' + button.dataset.deleteEvent) selectedStarKey = null;
        loadAllData();
      }
    } catch (err) {
      eventStatus.textContent = '撤回失败：' + err.message;
    }
  });

  // Scan Folder
  scanBtn.addEventListener('click', async () => {
    const folderPath = folderPathInput.value.trim();
    if (!folderPath) {
      alert('请输入文件夹路径');
      return;
    }

    scanStatus.textContent = '正在扫描文件夹，提取EXIF与时空信息...';
    scanBtn.disabled = true;

    try {
      const res = await fetch('/api/scan', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ folder_path: folderPath })
      });
      const data = await res.json();
      if (res.ok) {
        scanStatus.textContent = `扫描成功！收录媒体文件 ${data.scanned} 个（异常: ${data.errors}）。`;
        loadAllData();
      } else {
        scanStatus.textContent = `扫描失败: ${data.detail || '未知错误'}`;
      }
    } catch (err) {
      scanStatus.textContent = `请求失败: ${err.message}`;
    } finally {
      scanBtn.disabled = false;
    }
  });

  if (uploadOssBtn) {
    uploadOssBtn.addEventListener('click', async () => {
      scanStatus.textContent = '正在把已扫描的文件上传到 OSS，原文件仍留在本机…';
      uploadOssBtn.disabled = true;
      try {
        const res = await fetch('/api/upload-oss', { method: 'POST' });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          scanStatus.textContent = data.detail || '上传失败';
          return;
        }
        const problem = (data.errors || [])[0];
        scanStatus.textContent = '已上传 ' + data.uploaded + ' 个，跳过 ' + data.skipped + ' 个。' + (problem ? ' 失败：' + problem : '');
      } catch (error) {
        scanStatus.textContent = '上传失败：' + error.message;
      } finally {
        uploadOssBtn.disabled = false;
      }
    });
  }

  function renderTimeline(assets) {
    if (!assets || assets.length === 0) {
      timelineContainer.innerHTML = '<p style="color: var(--text-secondary);">暂无媒体记忆记录。</p>';
      return;
    }

    const grouped = {};
    assets.forEach(asset => {
      let dateKey = '未知日期';
      if (asset.shooting_time) {
        const parts = asset.shooting_time.split(' ');
        if (parts.length > 0) {
          dateKey = parts[0].replace(/:/g, '-');
        }
      }
      if (!grouped[dateKey]) grouped[dateKey] = [];
      grouped[dateKey].push(asset);
    });

    let html = '';
    const sortedDates = Object.keys(grouped).sort().reverse();

    sortedDates.forEach(date => {
      html += `<div class="timeline-day">`;
      const confidences = grouped[date].map((item) => item.time_confidence);
      let dateLabel = date;
      if (date === '未知日期' || confidences.every((item) => item === 'unknown')) dateLabel = '未知时间，不是确切的一天';
      else if (confidences.some((item) => item !== 'exif')) dateLabel = date + ' · 含推测或未知时间，不能当成事实';
      html += `<div class="timeline-date-header">${escapeHtml(dateLabel)}（${grouped[date].length} 个文件）</div>`;
      html += `<div class="assets-grid">`;

      grouped[date].forEach(asset => {
        const confidenceClass = `badge-${asset.time_confidence}`;
        const confidenceText = {
          'exif': 'EXIF 真实时间',
          'inferred': '文件修改时间推测',
          'unknown': '未知时间'
        }[asset.time_confidence] || asset.time_confidence;

        let personsHtml = '<div style="margin-top: 4px;"><strong>关联人物:</strong> ';
        if (asset.persons && asset.persons.length > 0) {
          asset.persons.forEach(pr => {
            personsHtml += `<span class="tag-pill">${escapeHtml(pr.name)} (${escapeHtml(pr.relation_type)}) <button type="button" data-unlink-person="${pr.id}" data-asset="${encodeURIComponent(asset.path)}">去掉</button></span>`;
          });
        } else {
          personsHtml += '<span style="color: #999;">无</span>';
        }
        personsHtml += '</div>';

        let personSelectHtml = `<div style="margin-top: 6px; display: flex; gap: 4px;">
          <select id="select-person-${btoa(asset.path).replace(/[^a-zA-Z0-9]/g, '')}" style="font-size: 11px; padding: 2px; background: #0f172a; color: white; border: 1px solid #334155; border-radius: 4px;">
            <option value="">关联亲友...</option>`;
        allPersons.forEach(p => {
          personSelectHtml += `<option value="${p.id}">${p.name} (${p.relation_type})</option>`;
        });
        personSelectHtml += `</select>
          <button type="button" data-link-asset="${encodeURIComponent(asset.path)}" style="font-size: 11px; padding: 2px 8px;">关联</button>
        </div>`;
        const stageOptions = (latestMilestones || []).map((item) => `<option value="${item.id}" ${String(asset.milestone_id) === String(item.id) ? 'selected' : ''}>${escapeHtml(item.title)}</option>`).join('');
        personSelectHtml += `<div class="row-actions"><select data-stage-for="${encodeURIComponent(asset.path)}"><option value="">归入多年阶段</option>${stageOptions}</select>
          <button type="button" data-remove-asset="${encodeURIComponent(asset.path)}">从记录移除</button></div>`;

        html += `
          <div class="asset-card">
            <div class="asset-info">
              <div><strong>类型:</strong> ${asset.file_type}</div>
              <div><strong>时间:</strong> ${asset.time_confidence === 'unknown' ? '未知，不是确切日期' : escapeHtml(asset.shooting_time || '无')}</div>
              <div><strong>阶段:</strong> ${escapeHtml(asset.milestone_title || '未归入')}</div>
              <div><span class="badge ${confidenceClass}">${confidenceText}</span></div>
              ${personsHtml}
              ${personSelectHtml}
              <div class="asset-path" title="${asset.path}">${asset.path}</div>
            </div>
          </div>
        `;
      });

      html += `</div></div>`;
    });

    timelineContainer.innerHTML = html;
  }

  window.linkPersonToAsset = async function(assetPath, selectId) {
    const selectElem = document.getElementById(selectId);
    if (!selectElem || !selectElem.value) {
      alert('请选择要关联的人物');
      return;
    }
    const personId = parseInt(selectElem.value);
    try {
      const res = await fetch('/api/asset-person', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ asset_path: assetPath, person_id: personId })
      });
      if (res.ok) {
        loadAllData();
      }
    } catch (err) {
      alert('关联失败: ' + err.message);
    }
  };

  function renderMap(mapData) {
    latestMapData = mapData;
    if (!map || !markersLayer) return;
    markersLayer.clearLayers();
    if (!mapData) return;

    const latLngs = [];

    if (mapData.profile && mapData.profile.birth_lat !== null && mapData.profile.birth_lon !== null) {
      const birthMarker = L.marker([mapData.profile.birth_lat, mapData.profile.birth_lon], {
        icon: L.divIcon({
          className: 'birth-marker',
          html: '<div style="background: #f43f5e; color: white; padding: 4px 8px; border-radius: 12px; font-weight: bold; font-size: 12px; white-space: nowrap; box-shadow: 0 0 10px rgba(244,63,94,0.8);">🏠 生命起点: ' + (mapData.profile.birth_place || '出生地') + '</div>'
        })
      });
      birthMarker.addTo(markersLayer);
      latLngs.push([mapData.profile.birth_lat, mapData.profile.birth_lon]);
    }

    if (mapData.assets) {
      mapData.assets.forEach(asset => {
        if (asset.latitude !== null && asset.longitude !== null) {
          const marker = L.marker([asset.latitude, asset.longitude]);
          marker.bindPopup(`<b>${asset.file_type}</b><br>${asset.shooting_time || '未知时间'}<br><small>${asset.path}</small>`);
          markersLayer.addLayer(marker);
          latLngs.push([asset.latitude, asset.longitude]);
        }
      });
    }

    if (latLngs.length > 0) {
      map.fitBounds(latLngs, { padding: [50, 50], maxZoom: 15 });
    }
  }

  function buildStarEvents(profile, milestones, lifeEvents, assets) {
    const nodes = [];
    if (profile && profile.birth_date) {
      const date = parseLifeDate(profile.birth_date);
      if (date) {
        nodes.push({
          key: 'birth',
          date,
          type: 'birth',
          title: profile.name ? ('生命起点 · ' + profile.name) : '生命起点',
          categoryLabel: '出生',
          detail: {
            summary: profile.birth_place ? ('出生于 ' + profile.birth_place) : '',
            emotion: '',
            insight: '',
            place: profile.birth_place || '',
            people: [],
            range: profile.birth_date
          }
        });
      }
    }

    (milestones || []).forEach((milestone) => {
      const date = parseLifeDate(milestone.start_date);
      if (!date) return;
      nodes.push({
        key: 'milestone-' + milestone.id,
        date,
        type: 'milestone',
        title: milestone.title,
        categoryLabel: CATEGORY_LABELS[milestone.category] || milestone.category || '阶段',
        detail: {
          summary: milestone.description || '',
          emotion: '',
          insight: '',
          place: '',
          people: [],
          range: (milestone.start_date || '') + (milestone.end_date ? ' ~ ' + milestone.end_date : '')
        }
      });
    });

    (lifeEvents || []).forEach((event) => {
      const date = parseLifeDate(event.event_date);
      if (!date) return;
      const emotion = event.emotion && event.emotion !== 'unspecified' ? (EMOTION_LABELS[event.emotion] || '') : '';
      nodes.push({
        key: 'event-' + event.id,
        date,
        type: event.category === 'death' ? 'death' : 'event',
        title: event.title,
        categoryLabel: CATEGORY_LABELS[event.category] || event.category || '经历',
        detail: {
          summary: event.summary || '',
          emotion,
          insight: event.insight || '',
          place: event.place_name || '',
          people: event.persons || [],
          range: event.end_date ? (event.event_date + ' ~ ' + event.end_date) : event.event_date
        }
      });
    });

    const deathDate = profile && profile.death_date ? parseLifeDate(profile.death_date) : null;
    if (deathDate) {
      const sameDay = nodes.some((node) => node.type === 'death' && formatLifeDate(node.date) === formatLifeDate(deathDate));
      if (!sameDay) {
        nodes.push({
          key: 'death',
          date: deathDate,
          type: 'death',
          title: '生命终点',
          categoryLabel: '生命终点',
          detail: {
            summary: '',
            emotion: '',
            insight: '',
            place: '',
            people: [],
            range: profile.death_date
          }
        });
      }
    }

    const byYear = new Map();
    (assets || []).forEach((asset) => {
      const date = parseLifeDate(asset.shooting_time);
      if (!date) return;
      const year = date.getFullYear();
      if (!byYear.has(year)) byYear.set(year, { exif: 0, inferred: 0, unknown: 0, total: 0, dates: [] });
      const bucket = byYear.get(year);
      bucket.total += 1;
      bucket.dates.push(date);
      if (asset.time_confidence === 'exif') bucket.exif += 1;
      else if (asset.time_confidence === 'inferred') bucket.inferred += 1;
      else bucket.unknown += 1;
    });
    byYear.forEach((bucket, year) => {
      const dates = bucket.dates.slice().sort((a, b) => a - b);
      nodes.push({
        key: 'memory-' + year,
        date: dates[Math.floor((dates.length - 1) / 2)],
        type: 'memory',
        title: year + ' 年的媒体记忆',
        categoryLabel: '媒体',
        detail: {
          summary: '这一年有 ' + bucket.total + ' 条本地媒体。星星落在这些文件时间的中间，不是某一天的新回忆。原文件还在原来的位置。',
          emotion: '',
          insight: '',
          place: '',
          people: [],
          confidence: bucket,
          range: String(year)
        }
      });
    });

    nodes.sort((a, b) => a.date - b.date || (TYPE_ORDER[a.type] - TYPE_ORDER[b.type]) || a.title.localeCompare(b.title, 'zh'));
    return nodes;
  }

  function renderStarDetail(node) {
    const detail = document.getElementById('starDetail');
    if (!detail) return;
    if (!node) {
      detail.innerHTML = '<span class="hint">星星可以拖到任意位置，已填写的内容不会变。下方只标出星空里已有的日期。</span>';
      return;
    }
    const people = (node.detail.people || []).map((person) => (
      escapeHtml(person.name) + '（' + escapeHtml(person.relation_type) + '）'
    )).join('、');
    const lines = [
      '<div class="star-detail-title">' + escapeHtml(node.title) + '</div>',
      '<div class="star-detail-meta">' + escapeHtml(node.categoryLabel) + ' · ' + escapeHtml(node.detail.range || formatLifeDate(node.date)) + '</div>'
    ];
    if (node.detail.emotion) lines.push('<div>心情：' + escapeHtml(node.detail.emotion) + '</div>');
    else if (node.type === 'event') lines.push('<div>心情未记录</div>');
    if (node.detail.place) lines.push('<div>地点：' + escapeHtml(node.detail.place) + '</div>');
    if (node.detail.summary) lines.push('<div>' + escapeHtml(node.detail.summary) + '</div>');
    if (node.detail.insight) lines.push('<div>当时的应对与感悟：' + escapeHtml(node.detail.insight) + '</div>');
    if (people) lines.push('<div>同行的人：' + people + '</div>');
    if (node.detail.confidence) {
      const confidence = node.detail.confidence;
      lines.push('<div>时间可信度：EXIF 真实时间 ' + confidence.exif + ' · 修改时间推测 ' + confidence.inferred + ' · 未知时间 ' + confidence.unknown + '</div>');
    }
    detail.innerHTML = lines.join('');
  }


  function drawMagicSky(width, height) {
    const washA = ctx.createRadialGradient(width * 0.18, height * 0.22, 20, width * 0.2, height * 0.3, width * 0.62);
    washA.addColorStop(0, 'rgba(109, 76, 186, 0.34)');
    washA.addColorStop(0.55, 'rgba(37, 64, 130, 0.12)');
    washA.addColorStop(1, 'rgba(11, 15, 25, 0)');
    ctx.fillStyle = washA;
    ctx.fillRect(0, 0, width, height);
    const washB = ctx.createRadialGradient(width * 0.82, height * 0.78, 10, width * 0.78, height * 0.8, width * 0.4);
    washB.addColorStop(0, 'rgba(180, 92, 150, 0.16)');
    washB.addColorStop(1, 'rgba(11, 15, 25, 0)');
    ctx.fillStyle = washB;
    ctx.fillRect(0, 0, width, height);

    const moonX = width * 0.84;
    const moonY = Math.max(78, height * 0.16);
    const moonR = Math.max(26, Math.min(40, width * 0.028));
    const glow = ctx.createRadialGradient(moonX, moonY, moonR * 0.2, moonX, moonY, moonR * 4.2);
    glow.addColorStop(0, 'rgba(255, 236, 196, 0.34)');
    glow.addColorStop(0.45, 'rgba(255, 214, 150, 0.08)');
    glow.addColorStop(1, 'rgba(255, 214, 150, 0)');
    ctx.fillStyle = glow;
    ctx.beginPath();
    ctx.arc(moonX, moonY, moonR * 4.2, 0, Math.PI * 2);
    ctx.fill();
    ctx.save();
    ctx.fillStyle = '#f7efd2';
    ctx.beginPath();
    ctx.arc(moonX, moonY, moonR, 0, Math.PI * 2);
    ctx.arc(moonX + moonR * 0.46, moonY - moonR * 0.08, moonR * 0.84, 0, Math.PI * 2, true);
    ctx.fill('evenodd');
    ctx.restore();

    if (!skyField || skyField.width !== width || skyField.height !== height) {
      const stars = [];
      for (let i = 0; i < 160; i++) {
        const n = i + 1;
        stars.push({
          x: ((Math.sin(n * 12.9898) * 43758.5453) % 1 + 1) % 1,
          y: ((Math.cos(n * 78.233) * 24634.6345) % 1 + 1) % 1,
          r: i % 17 === 0 ? 2.1 : i % 5 === 0 ? 1.25 : 0.65,
          phase: (i * 1.37) % (Math.PI * 2),
          speed: 1.1 + (i % 7) * 0.38,
          spark: i % 17 === 0
        });
      }
      skyField = { width: width, height: height, stars: stars };
    }

    const t = (skyTime || 0) / 1000;
    skyField.stars.forEach((star) => {
      const tw = 0.15 + 0.85 * Math.pow(0.5 + 0.5 * Math.sin(t * star.speed + star.phase), 1.6);
      const x = star.x * width;
      const y = star.y * height;
      ctx.save();
      ctx.globalAlpha = tw;
      ctx.fillStyle = star.spark ? '#fff4c8' : '#f8fafc';
      ctx.beginPath();
      ctx.arc(x, y, star.r, 0, Math.PI * 2);
      ctx.fill();
      if (star.spark) {
        ctx.strokeStyle = 'rgba(255, 244, 214, ' + (0.25 + tw * 0.55) + ')';
        ctx.lineWidth = 0.7;
        const arm = 3 + tw * 5;
        ctx.beginPath();
        ctx.moveTo(x - arm, y);
        ctx.lineTo(x + arm, y);
        ctx.moveTo(x, y - arm);
        ctx.lineTo(x, y + arm);
        ctx.stroke();
      }
      ctx.restore();
    });
    ctx.globalAlpha = 1;
  }

  function renderStarrySky(profile, milestones, lifeEvents, assets, options) {
    options = options || {};
    latestProfile = profile || null;
    latestMilestones = milestones || [];
    latestEvents = lifeEvents || [];
    latestAssets = assets || [];

    const container = canvas.parentElement;
    const width = container.clientWidth || 800;
    const height = container.clientHeight || 460;
    const dpr = window.devicePixelRatio || 1;
    const targetW = Math.max(1, Math.floor(width * dpr));
    const targetH = Math.max(1, Math.floor(height * dpr));
    if (canvas.width !== targetW || canvas.height !== targetH) {
      canvas.width = targetW;
      canvas.height = targetH;
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);
    drawMagicSky(width, height);

    const nodes = buildStarEvents(profile, milestones, lifeEvents, assets);
    starNodes = [];
    if (nodes.length === 0) {
      ctx.fillStyle = '#94a3b8';
      ctx.font = '14px sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText('先写下出生日期或一段经历，星星会按真实时间出现。', width / 2, height / 2);
      skyHasBirth = false;
      skyAlive = true;
      if (!options.live) {
        renderStarDetail(null);
        if (!skyLoopId) skyLoopId = requestAnimationFrame(tickSky);
      }
      return;
    }

    const dayMs = 86400000;
    const realTimes = nodes.map((node) => node.date.getTime());
    const dataStart = Math.min.apply(null, realTimes);
    const dataEnd = Math.max.apply(null, realTimes);
    const dataSpan = Math.max(dataEnd - dataStart, dayMs);
    const fittedPad = dataSpan * 0.08;
    const start = dataStart - fittedPad;
    const end = dataEnd + fittedPad;
    const span = Math.max(dayMs, end - start);

    const caption = document.querySelector('.sky-caption');
    const header = document.querySelector('header');
    const captionSpace = (caption ? caption.offsetHeight : 132) + 52;
    const headerSpace = (header ? header.offsetHeight : 72) + 16;
    const padX = Math.max(72, Math.min(120, width * 0.08));
    const axisY = Math.max(height * 0.58, height - captionSpace);
    const usableWidth = Math.max(1, width - padX * 2);
    const skyTop = headerSpace + 8;
    const skyBottom = Math.max(skyTop + 120, axisY - 36);
    skyLayout = { width: width, height: height, padX: padX, axisY: axisY };

    const timeRatio = (time) => (time - start) / span;
    const defaultSpot = (time, index) => {
      const ratio = Math.min(1, Math.max(0, timeRatio(time)));
      return {
        x: padX + ratio * usableWidth,
        y: skyTop + (skyBottom - skyTop) * (0.42 + Math.sin(ratio * Math.PI + index) * 0.12)
      };
    };
    const saved = loadStarLayout();
    const placed = nodes.map((node, index) => {
      const spot = defaultSpot(node.date.getTime(), index);
      let x = spot.x;
      let y = spot.y;
      const kept = saved[node.key];
      if (kept && Number.isFinite(kept.x) && Number.isFinite(kept.y)) {
        x = kept.x * width;
        y = kept.y * height;
      }
      if (skyDrag && skyDrag.key === node.key && skyDrag.x != null) {
        x = skyDrag.x;
        y = skyDrag.y;
      }
      return { node, x: x, y: y };
    });

    ctx.strokeStyle = 'rgba(148, 163, 184, 0.28)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(padX, axisY);
    ctx.lineTo(width - padX, axisY);
    ctx.stroke();

    const ticks = [];
    const seenLabels = {};
    nodes.forEach((node) => {
      const label = formatLifeDate(node.date);
      if (seenLabels[label]) return;
      seenLabels[label] = true;
      const ratio = Math.min(1, Math.max(0, timeRatio(node.date.getTime())));
      ticks.push({ x: padX + ratio * usableWidth, label: label });
    });
    ticks.sort((a, b) => a.x - b.x);

    ctx.fillStyle = '#94a3b8';
    ctx.font = '11px sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    const rows = [];
    ticks.forEach((tick) => {
      const widthOf = ctx.measureText(tick.label).width + 12;
      let row = 0;
      while (rows[row] && Math.abs(tick.x - rows[row]) < widthOf) row += 1;
      if (row > 1) return;
      rows[row] = tick.x;
      ctx.fillText(tick.label, tick.x, axisY + 8 + row * 14);
      ctx.beginPath();
      ctx.moveTo(tick.x, axisY - 4);
      ctx.lineTo(tick.x, axisY + 4);
      ctx.stroke();
    });

    function lifePoint(p0, p1, p2, p3, t) {
      const t2 = t * t;
      const t3 = t2 * t;
      return {
        x: 0.5 * ((2 * p1.x) + (-p0.x + p2.x) * t + (2 * p0.x - 5 * p1.x + 4 * p2.x - p3.x) * t2 + (-p0.x + 3 * p1.x - 3 * p2.x + p3.x) * t3),
        y: 0.5 * ((2 * p1.y) + (-p0.y + p2.y) * t + (2 * p0.y - 5 * p1.y + 4 * p2.y - p3.y) * t2 + (-p0.y + 3 * p1.y - 3 * p2.y + p3.y) * t3)
      };
    }

    function buildLifeSamples(points) {
      const samples = [{ x: points[0].x, y: points[0].y, segment: 0 }];
      const segSteps = 26;
      for (let i = 0; i < points.length - 1; i++) {
        const p0 = points[Math.max(0, i - 1)];
        const p1 = points[i];
        const p2 = points[i + 1];
        const p3 = points[Math.min(points.length - 1, i + 2)];
        const chord = Math.max(1, Math.hypot(p2.x - p1.x, p2.y - p1.y));
        const nx = -(p2.y - p1.y) / chord;
        const ny = (p2.x - p1.x) / chord;
        const years = Math.abs(p2.node.date - p1.node.date) / (365.25 * 86400000);
        const waves = years >= 5 ? 3 : 2;
        const amp = Math.min(22, 10 + chord * 0.03);
        for (let step = 1; step <= segSteps; step++) {
          const t = step / segSteps;
          const spot = lifePoint(p0, p1, p2, p3, t);
          const wave = Math.sin(Math.PI * waves * t) * amp;
          samples.push({ x: spot.x + nx * wave, y: spot.y + ny * wave, segment: i });
        }
      }
      let total = 0;
      samples[0].dist = 0;
      for (let i = 1; i < samples.length; i++) {
        total += Math.hypot(samples[i].x - samples[i - 1].x, samples[i].y - samples[i - 1].y);
        samples[i].dist = total;
      }
      samples.forEach((sample) => {
        sample.u = total > 0 ? sample.dist / total : 0;
      });
      return samples;
    }

    function strokeLifeSamples(samples) {
      ctx.beginPath();
      ctx.moveTo(samples[0].x, samples[0].y);
      for (let i = 1; i < samples.length - 1; i++) {
        const xc = (samples[i].x + samples[i + 1].x) / 2;
        const yc = (samples[i].y + samples[i + 1].y) / 2;
        ctx.quadraticCurveTo(samples[i].x, samples[i].y, xc, yc);
      }
      const last = samples[samples.length - 1];
      ctx.lineTo(last.x, last.y);
    }

    if (placed.length > 1) {
      const ordered = placed.slice().sort((a, b) => a.node.date.getTime() - b.node.date.getTime());
      const birthPoint = ordered.find((point) => point.node.type === 'birth');
      const through = birthPoint
        ? [birthPoint].concat(ordered.filter((point) => point !== birthPoint && point.node.date.getTime() >= birthPoint.node.date.getTime()))
        : ordered;
      const samples = buildLifeSamples(through);
      lifeSamples = samples;
      const head = ((skyTime || 0) % 5600) / 5600;
      ctx.save();
      ctx.lineCap = 'round';
      ctx.lineJoin = 'round';
      strokeLifeSamples(samples);
      ctx.strokeStyle = 'rgba(251, 191, 36, 0.14)';
      ctx.lineWidth = 8;
      ctx.stroke();
      for (let i = 1; i < samples.length; i++) {
        const from = samples[i - 1];
        const to = samples[i];
        const u = (from.u + to.u) / 2;
        ctx.beginPath();
        ctx.moveTo(from.x, from.y);
        ctx.lineTo(to.x, to.y);
        ctx.strokeStyle = 'rgba(253, 230, 138, ' + (0.42 + u * 0.5).toFixed(3) + ')';
        ctx.lineWidth = 1.15 + u * 1.7;
        ctx.stroke();
        const behind = head - u;
        if (behind >= 0 && behind < 0.16) {
          const glow = 1 - behind / 0.16;
          ctx.strokeStyle = 'rgba(255, 251, 235, ' + (0.2 + glow * 0.75).toFixed(3) + ')';
          ctx.lineWidth = 1.8 + glow * 3.4 + u * 1.1;
          ctx.stroke();
        }
      }
      ctx.restore();
    }

    function storyKind(from, to) {
      const start = from.type === 'birth' || /出生|起点/.test(from.title);
      if (start && /走路|行走|学步/.test(to.title)) return 'learn-walk';
      return '';
    }

    function drawStoryLight(points, samples) {
      const time = (skyTime || 0) / 1000;
      for (let index = 0; index < points.length - 1; index++) {
        const from = points[index];
        const to = points[index + 1];
        if (storyKind(from.node, to.node) !== 'learn-walk') continue;
        const part = samples.filter((sample) => sample.segment === index);
        if (part.length < 4) continue;
        const nearest = (point) => {
          let best = 0;
          let dist = Infinity;
          part.forEach((sample, sampleIndex) => {
            const gap = Math.hypot(sample.x - point.x, sample.y - point.y);
            if (gap < dist) {
              dist = gap;
              best = sampleIndex;
            }
          });
          return best;
        };
        const fromIndex = nearest(from);
        const toIndex = nearest(to);
        const span = Math.max(1, Math.abs(toIndex - fromIndex));
        const dir = toIndex >= fromIndex ? 1 : -1;
        [['crawl', 0.12], ['rise', 0.4], ['walk', 0.68], ['smile', 0.94]].forEach((item, poseIndex) => {
          const at = fromIndex + dir * Math.min(span - 1, Math.floor(item[1] * span));
          const ahead = Math.min(part.length - 1, Math.max(0, at + dir));
          const here = part[Math.min(part.length - 1, Math.max(0, at))];
          const next = part[ahead];
          const angle = Math.atan2(next.y - here.y, next.x - here.x);
          const lift = poseIndex === 3 ? 22 : 14;
          drawLifePose(here.x - Math.sin(angle) * lift, here.y + Math.cos(angle) * lift, angle, item[0], time + poseIndex);
        });
      }
    }

    function limb(x1, y1, x2, y2, radius) {
      const ang = Math.atan2(y2 - y1, x2 - x1);
      const len = Math.hypot(x2 - x1, y2 - y1);
      ctx.save();
      ctx.translate(x1, y1);
      ctx.rotate(ang);
      const shade = ctx.createLinearGradient(0, -radius, 0, radius);
      shade.addColorStop(0, '#f3c2a8');
      shade.addColorStop(0.5, '#e2a88c');
      shade.addColorStop(1, '#c88870');
      ctx.fillStyle = shade;
      ctx.beginPath();
      ctx.ellipse(len / 2, 0, len / 2, radius, 0, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
    }

    function realHead(x, y, radius) {
      const skin = ctx.createRadialGradient(x - radius * 0.3, y - radius * 0.35, radius * 0.2, x, y, radius);
      skin.addColorStop(0, '#f6d2be');
      skin.addColorStop(0.7, '#e7b396');
      skin.addColorStop(1, '#c98972');
      ctx.fillStyle = skin;
      ctx.beginPath();
      ctx.ellipse(x, y, radius * 0.92, radius, 0, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = '#8d5a42';
      ctx.beginPath();
      ctx.ellipse(x, y - radius * 0.72, radius * 0.78, radius * 0.38, 0, Math.PI, 0);
      ctx.fill();
      ctx.fillStyle = '#5c4033';
      ctx.beginPath();
      ctx.arc(x - radius * 0.28, y - radius * 0.05, radius * 0.06, 0, Math.PI * 2);
      ctx.arc(x + radius * 0.28, y - radius * 0.05, radius * 0.06, 0, Math.PI * 2);
      ctx.fill();
    }

    function drawLifePose(x, y, angle, pose, time) {
      ctx.save();
      ctx.translate(x, y);
      ctx.rotate(angle);
      const breathe = Math.sin(time * 1.6) * 0.6;
      if (pose === 'crawl') {
        realHead(16, -2 + breathe, 7.5);
        limb(-18, 4, 14, 3, 4.2);
        limb(-8, 2, -14, 9, 2.2);
        limb(6, 2, 2, 9, 2.2);
      } else if (pose === 'rise') {
        realHead(2, -16 + breathe, 7.2);
        limb(0, -8, 1, 8, 4);
        limb(0, -2, -8, 4, 2.1);
        limb(1, 8, -3, 16, 2.3);
        limb(1, 8, 7, 15, 2.3);
      } else if (pose === 'walk') {
        const step = Math.sin(time * 4) * 3;
        realHead(0, -20 + breathe, 7);
        limb(0, -12, 0, 6, 3.8);
        limb(0, -6, -7, 0, 2);
        limb(0, 6, -4 + step, 16, 2.2);
        limb(0, 6, 5 - step, 16, 2.2);
      } else {
        realHead(0, -21 + breathe, 7.2);
        limb(0, -13, 0, 7, 3.8);
        limb(0, 7, -4, 17, 2.2);
        limb(0, 7, 4, 17, 2.2);
        ctx.strokeStyle = 'rgba(120, 64, 48, 0.65)';
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.arc(0, -18, 2.4, 0.2, Math.PI - 0.2);
        ctx.stroke();
      }
      ctx.restore();
    }

    const colors = {
      birth: '#f43f5e',
      death: '#e2e8f0',
      milestone: '#fbbf24',
      event: '#38bdf8',
      memory: '#94a3b8'
    };
    const glows = {
      birth: 'rgba(244, 63, 94, 0.8)',
      death: 'rgba(226, 232, 240, 0.75)',
      milestone: 'rgba(251, 191, 36, 0.8)',
      event: 'rgba(56, 189, 248, 0.8)',
      memory: 'rgba(148, 163, 184, 0.45)'
    };

    function kickWave(t, phase) {
      const cycle = (t * 0.48 + phase) % 1;
      if (cycle < 0.66) return 0;
      const u = (cycle - 0.66) / 0.34;
      return Math.sin(u * Math.PI);
    }

    function drawNewborn(x, y, time) {
      const size = Math.max(56, Math.min(66, height * 0.09));
      const t = (time || 0) / 1000;
      const breath = Math.sin(t * 1.7);
      const kickA = kickWave(t, 0);
      const kickB = kickWave(t, 0.5);
      const toe = Math.sin(t * 5.2) * 0.22;

      ctx.save();
      ctx.translate(x, y);
      const sc = size / 92;
      ctx.scale(sc * (1 + breath * 0.012), sc * (1 + breath * 0.02));

      const aura = ctx.createRadialGradient(0, 6, 4, 0, 8, 56);
      aura.addColorStop(0, 'rgba(255, 214, 166, 0.42)');
      aura.addColorStop(0.42, 'rgba(167, 139, 250, 0.18)');
      aura.addColorStop(1, 'rgba(167, 139, 250, 0)');
      ctx.fillStyle = aura;
      ctx.beginPath();
      ctx.ellipse(0, 8, 54, 44, 0, 0, Math.PI * 2);
      ctx.fill();

      for (let i = 0; i < 8; i++) {
        const ang = t * 0.62 + i * 0.82;
        const rad = 32 + (i % 3) * 8;
        const tw = 0.3 + 0.7 * (0.5 + 0.5 * Math.sin(t * 3.1 + i * 1.4));
        ctx.globalAlpha = tw;
        ctx.fillStyle = i % 2 ? '#fde68a' : '#e9d5ff';
        ctx.beginPath();
        ctx.arc(Math.cos(ang) * rad, Math.sin(ang) * rad * 0.7, i % 3 === 0 ? 1.8 : 1.05, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.globalAlpha = 1;

      function capsule(x1, y1, x2, y2, r1, r2, mid) {
        const ang = Math.atan2(y2 - y1, x2 - x1);
        const len = Math.hypot(x2 - x1, y2 - y1);
        ctx.save();
        ctx.translate(x1, y1);
        ctx.rotate(ang);
        const g = ctx.createLinearGradient(0, -r1, 0, r1);
        g.addColorStop(0, '#fff1e4');
        g.addColorStop(0.48, mid);
        g.addColorStop(1, '#e4aa92');
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.arc(0, 0, r1, Math.PI / 2, Math.PI * 1.5);
        ctx.arc(len, 0, r2, -Math.PI / 2, Math.PI / 2);
        ctx.closePath();
        ctx.fill();
        ctx.restore();
      }

      function limbEnd(hx, hy, thigh, shin, hipAngle, kneeBend) {
        const kx = hx + Math.cos(hipAngle) * thigh;
        const ky = hy + Math.sin(hipAngle) * thigh;
        const sa = hipAngle + kneeBend;
        return {
          kx: kx,
          ky: ky,
          fx: kx + Math.cos(sa) * shin,
          fy: ky + Math.sin(sa) * shin,
          sa: sa
        };
      }

      function foot(fx, fy, ang, bright) {
        ctx.save();
        ctx.translate(fx, fy);
        ctx.rotate(ang);
        const g = ctx.createRadialGradient(-1, -1, 1, 1, 1, 9);
        g.addColorStop(0, bright ? '#fff4ea' : '#f6d0bc');
        g.addColorStop(1, bright ? '#f0c2aa' : '#d9a08c');
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.ellipse(3.4, 0.3, 6.1, 3.0, 0, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = bright ? '#f8d5c2' : '#e7b39e';
        for (let i = 0; i < 5; i++) {
          ctx.beginPath();
          ctx.arc(8.2, -2.15 + i * 1.12, i === 4 ? 1.05 : 1.22, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.restore();
      }

      const far = limbEnd(3, 10, 15, 13, -1.85 + kickB * 0.18, 2.55 - kickB * 0.85);
      capsule(5, 9, far.kx, far.ky, 5.4, 4.5, '#e8b59c');
      capsule(far.kx, far.ky, far.fx, far.fy, 4.3, 3.3, '#f0c4ad');
      foot(far.fx, far.fy, far.sa + 0.55 + toe * 0.7, false);

      const body = ctx.createRadialGradient(-6, -1, 2, 2, 5, 24);
      body.addColorStop(0, '#ffe7d6');
      body.addColorStop(0.58, '#f3c3a8');
      body.addColorStop(1, '#e2a88e');
      ctx.fillStyle = body;
      ctx.beginPath();
      ctx.ellipse(2, 5, 16, 14, -0.18, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = 'rgba(255, 238, 224, 0.5)';
      ctx.beginPath();
      ctx.ellipse(-1, 3, 7.5, 6, -0.3, 0, Math.PI * 2);
      ctx.fill();

      const near = limbEnd(8, 14, 16, 14, -1.45 + kickA * 0.22, 2.35 - kickA * 1.05);
      capsule(7, 14, near.kx, near.ky, 5.8, 4.8, '#f7ccb6');
      capsule(near.kx, near.ky, near.fx, near.fy, 4.6, 3.4, '#f8d4c0');
      foot(near.fx, near.fy, near.sa + 0.42 + toe, true);

      capsule(-1, 3, -14, 12, 3.4, 2.5, '#f3c6ae');
      ctx.fillStyle = '#ffe5d4';
      ctx.beginPath();
      ctx.arc(-15, 13, 2.7, 0, Math.PI * 2);
      ctx.fill();

      const head = ctx.createRadialGradient(-12, -24, 3, -2, -16, 22);
      head.addColorStop(0, '#fff3e8');
      head.addColorStop(0.5, '#f6ccb8');
      head.addColorStop(1, '#e6ab92');
      ctx.fillStyle = head;
      ctx.beginPath();
      ctx.ellipse(-3, -17, 16.2, 14.8, -0.12, 0, Math.PI * 2);
      ctx.fill();

      ctx.fillStyle = '#efbfa6';
      ctx.beginPath();
      ctx.ellipse(9, -16, 2.8, 3.8, 0.25, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = 'rgba(210, 140, 120, 0.45)';
      ctx.beginPath();
      ctx.ellipse(9.2, -16, 1.3, 2.1, 0.25, 0, Math.PI * 2);
      ctx.fill();

      capsule(-9, -8, -18, -16, 3.2, 2.4, '#f6d0ba');
      ctx.fillStyle = '#ffe8d8';
      ctx.beginPath();
      ctx.arc(-19, -17, 2.5, 0, Math.PI * 2);
      ctx.fill();

      ctx.strokeStyle = 'rgba(68, 46, 40, 0.78)';
      ctx.lineWidth = 1.15;
      ctx.lineCap = 'round';
      ctx.beginPath();
      ctx.moveTo(-14, -29);
      ctx.quadraticCurveTo(-4, -36, 8, -28);
      ctx.moveTo(-9, -30);
      ctx.quadraticCurveTo(-1, -37, 3, -29);
      ctx.moveTo(3, -29);
      ctx.quadraticCurveTo(10, -34, 13, -24);
      ctx.stroke();

      ctx.strokeStyle = 'rgba(116, 70, 62, 0.88)';
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      ctx.arc(-10, -17, 3.3, 0.28, Math.PI - 0.28);
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(-13.1, -17.1);
      ctx.lineTo(-14.5, -18.6);
      ctx.stroke();

      ctx.strokeStyle = 'rgba(186, 116, 100, 0.85)';
      ctx.lineWidth = 1.05;
      ctx.beginPath();
      ctx.moveTo(-17.4, -14.6);
      ctx.quadraticCurveTo(-19.4, -12.6, -17, -11.4);
      ctx.stroke();

      ctx.strokeStyle = 'rgba(196, 102, 108, 0.8)';
      ctx.beginPath();
      ctx.arc(-14, -9.4, 1.8, 0.15, Math.PI - 0.15);
      ctx.stroke();

      ctx.fillStyle = 'rgba(228, 112, 118, 0.28)';
      ctx.beginPath();
      ctx.ellipse(-7.5, -11.5, 3.4, 1.9, -0.2, 0, Math.PI * 2);
      ctx.fill();

      ctx.restore();
      return size;
    }

    placed.forEach((point) => {
      const kind = point.node.type;
      if (kind === 'birth') {
        const size = drawNewborn(point.x, point.y, skyTime);
        ctx.fillStyle = '#f8fafc';
        ctx.font = '12px sans-serif';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'alphabetic';
        ctx.fillText(formatLifeDate(point.node.date), point.x, point.y + size / 2 + 18);
        ctx.font = '11px sans-serif';
        const who = (latestProfile && latestProfile.name) ? latestProfile.name : '我';
        ctx.fillText('起点 · ' + who, point.x, point.y - size / 2 - 10);
        starNodes.push({ x: point.x, y: point.y, radius: size / 2 + 8, event: point.node });
        return;
      }
      const radius = kind === 'death' ? 8 : kind === 'milestone' ? 6 : kind === 'event' ? 5.5 : 3.5;
      const gradient = ctx.createRadialGradient(point.x, point.y, 0, point.x, point.y, radius * 3.2);
      gradient.addColorStop(0, glows[kind] || glows.event);
      gradient.addColorStop(1, 'rgba(0,0,0,0)');
      ctx.globalAlpha = kind === 'memory' ? 0.85 : 1;
      ctx.fillStyle = gradient;
      ctx.beginPath();
      ctx.arc(point.x, point.y, radius * 3.2, 0, Math.PI * 2);
      ctx.fill();

      ctx.globalAlpha = 1;
      ctx.fillStyle = colors[kind] || colors.event;
      ctx.beginPath();
      ctx.arc(point.x, point.y, radius, 0, Math.PI * 2);
      ctx.fill();

      if (point.node.key === selectedStarKey) {
        ctx.strokeStyle = '#f8fafc';
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.arc(point.x, point.y, radius + 5, 0, Math.PI * 2);
        ctx.stroke();
      }

      if (kind !== 'memory') {
        ctx.fillStyle = '#f0f4f8';
        ctx.font = '11px sans-serif';
        ctx.textAlign = 'center';
        const label = point.node.title.length > 12 ? point.node.title.slice(0, 12) + '…' : point.node.title;
        ctx.fillText(label, point.x, point.y - radius - 8);
        if (kind === 'event' || kind === 'milestone') {
          ctx.fillStyle = '#cbd5e1';
          ctx.font = '10px sans-serif';
          ctx.fillText(formatLifeDate(point.node.date), point.x, point.y + radius + 14);
        }
      }

      starNodes.push({ x: point.x, y: point.y, radius: radius + 8, event: point.node });
    });

    skyHasBirth = nodes.some((node) => node.type === 'birth');
    skyAlive = true;
    if (!options.live) {
      renderStarDetail(nodes.find((node) => node.key === selectedStarKey) || null);
      if (skyAlive && !skyLoopId) skyLoopId = requestAnimationFrame(tickSky);
      if (!skyAlive && skyLoopId) {
        cancelAnimationFrame(skyLoopId);
        skyLoopId = 0;
      }
    }
  }

  function tickSky(now) {
    skyTime = now;
    renderStarrySky(latestProfile, latestMilestones, latestEvents, latestAssets, { live: true });
    if (skyAlive) skyLoopId = requestAnimationFrame(tickSky);
    else skyLoopId = 0;
  }

  canvas.addEventListener('mousemove', (event) => {
    const rect = canvas.getBoundingClientRect();
    const mouseX = event.clientX - rect.left;
    const mouseY = event.clientY - rect.top;
    let hovered = null;
    for (const node of starNodes) {
      if (Math.hypot(node.x - mouseX, node.y - mouseY) <= node.radius) {
        hovered = node;
        break;
      }
    }
    if (skyDrag) return;
    if (hovered) {
      canvas.style.cursor = canDragStar(hovered.event) ? 'grab' : 'pointer';
      tooltip.style.display = 'block';
      tooltip.style.left = (hovered.x + 15) + 'px';
      tooltip.style.top = (hovered.y - 10) + 'px';
      const when = hovered.event.type === 'memory'
        ? hovered.event.detail.range + ' 年'
        : formatLifeDate(hovered.event.date);
      tooltip.innerHTML = '<strong>' + escapeHtml(hovered.event.title) + '</strong><br><small>' +
        escapeHtml(hovered.event.categoryLabel) + ' · ' + escapeHtml(when) + '</small>';
    } else {
      canvas.style.cursor = 'default';
      tooltip.style.display = 'none';
    }
  });

  canvas.addEventListener('mouseleave', () => {
    tooltip.style.display = 'none';
  });

  function canDragStar(node) {
    return !!node;
  }

  function loadStarLayout() {
    return starLayoutMemory || {};
  }

  async function saveStarLayout(key, x, y) {
    const width = Math.max(1, skyLayout ? skyLayout.width : 1);
    const height = Math.max(1, skyLayout ? skyLayout.height : 1);
    const point = { x: x / width, y: y / height };
    starLayoutMemory[key] = point;
    const res = await fetch('/api/stars', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ key: key, x: point.x, y: point.y })
    });
    if (!res.ok) console.error('Failed to save star position');
  }

  canvas.addEventListener('pointerdown', (event) => {
    if (!skyLayout) return;
    const rect = canvas.getBoundingClientRect();
    const mouseX = event.clientX - rect.left;
    const mouseY = event.clientY - rect.top;
    let hit = null;
    for (const node of starNodes) {
      if (canDragStar(node.event) && Math.hypot(node.x - mouseX, node.y - mouseY) <= node.radius) {
        hit = node;
        break;
      }
    }
    if (!hit) return;
    skyDrag = {
      key: hit.event.key,
      pointerId: event.pointerId,
      moved: false,
      dx: mouseX - hit.x,
      dy: mouseY - hit.y,
      x: hit.x,
      y: hit.y
    };
    canvas.setPointerCapture(event.pointerId);
    canvas.style.cursor = 'grabbing';
    tooltip.style.display = 'none';
    event.preventDefault();
  });

  canvas.addEventListener('pointermove', (event) => {
    if (!skyDrag || event.pointerId !== skyDrag.pointerId || !skyLayout) return;
    const rect = canvas.getBoundingClientRect();
    const mouseX = event.clientX - rect.left;
    const mouseY = event.clientY - rect.top;
    const x = mouseX - skyDrag.dx;
    const y = mouseY - skyDrag.dy;
    if (Math.hypot(x - skyDrag.x, y - skyDrag.y) > 3) skyDrag.moved = true;
    if (!skyDrag.moved) return;
    const margin = 28;
    skyDrag.x = Math.min(skyLayout.width - margin, Math.max(margin, x));
    skyDrag.y = Math.min(skyLayout.height - margin, Math.max(margin, y));
    renderStarrySky(latestProfile, latestMilestones, latestEvents, latestAssets, { live: true });
  });

  canvas.addEventListener('pointerup', (event) => {
    if (!skyDrag || event.pointerId !== skyDrag.pointerId) return;
    const drag = skyDrag;
    skyDrag = null;
    canvas.style.cursor = 'default';
    if (!drag.moved) return;
    suppressStarClick = true;
    saveStarLayout(drag.key, drag.x, drag.y);
    renderStarrySky(latestProfile, latestMilestones, latestEvents, latestAssets);
  });

  canvas.addEventListener('pointercancel', () => {
    skyDrag = null;
  });

  canvas.addEventListener('click', (event) => {
    if (suppressStarClick) {
      suppressStarClick = false;
      return;
    }
    const rect = canvas.getBoundingClientRect();
    const mouseX = event.clientX - rect.left;
    const mouseY = event.clientY - rect.top;
    let hit = null;
    for (const node of starNodes) {
      if (Math.hypot(node.x - mouseX, node.y - mouseY) <= node.radius) {
        hit = node;
        break;
      }
    }
    selectedStarKey = hit ? hit.event.key : null;
    renderStarrySky(latestProfile, latestMilestones, latestEvents, latestAssets);
    if (hit && !new URLSearchParams(location.search).get('share')) {
      event.stopPropagation();
      showMemory(hit.event);
    }
  });


  const lineMenu = document.getElementById('lineMenu');
  const lineEditor = document.getElementById('lineEditor');
  let lineEditId = null;

  function placeNear(element, clientX, clientY) {
    element.hidden = false;
    const width = 240;
    const left = Math.min(clientX + 8, window.innerWidth - width - 12);
    const top = Math.min(clientY + 8, window.innerHeight - 220);
    element.style.left = Math.max(8, left) + 'px';
    element.style.top = Math.max(8, top) + 'px';
  }

  function hideLinePopups() {
    if (lineMenu) lineMenu.hidden = true;
    if (lineEditor) lineEditor.hidden = true;
  }

  function openLineEditor(mode, node, date, clientX, clientY) {
    lineMenu.hidden = true;
    lineEditId = mode === 'edit' && node && node.key.indexOf('event-') === 0 ? Number(node.key.slice(6)) : null;
    document.getElementById('lineEditorTitle').textContent = lineEditId ? '编辑这段' : '新增一段';
    document.getElementById('lineName').value = lineEditId ? (node.title || '') : '';
    document.getElementById('lineDate').value = lineEditId ? formatLifeDate(node.date) : formatLifeDate(date);
    const found = lineEditId ? (latestEvents || []).find((item) => item.id === lineEditId) : null;
    document.getElementById('lineSummary').value = found ? (found.summary || '') : '';
    document.getElementById('lineEditorStatus').textContent = '';
    lineEditor.dataset.after = lineMenu.dataset.after || '';
    lineEditor.dataset.before = lineMenu.dataset.before || '';
    placeNear(lineEditor, clientX, clientY);
    document.getElementById('lineName').focus();
  }

  canvas.addEventListener('contextmenu', (event) => {
    if (new URLSearchParams(location.search).get('share')) return;
    const rect = canvas.getBoundingClientRect();
    const x = event.clientX - rect.left;
    const y = event.clientY - rect.top;
    let hitStar = null;
    for (const node of starNodes) {
      if (Math.hypot(node.x - x, node.y - y) <= node.radius) {
        hitStar = node.event;
        break;
      }
    }
    if (hitStar) {
      event.preventDefault();
      const buttons = ['<button type="button" data-node-add="1">新增轨迹</button>', '<button type="button" data-node-upload="1">上传图片或视频</button>'];
      if (hitStar.type === 'event' || hitStar.type === 'milestone') {
        buttons.push('<button type="button" data-node-delete="1">删除轨迹</button>');
      }
      lineMenu.innerHTML = buttons.join('');
      const ordered = (starNodes || []).map((item) => item.event).filter(Boolean).sort((a, b) => a.date - b.date);
      const index = ordered.findIndex((item) => item.key === hitStar.key);
      const next = index >= 0 ? ordered[index + 1] : null;
      lineMenu.dataset.node = hitStar.key;
      lineMenu.dataset.mid = String(hitStar.date.getTime() + 86400000);
      lineMenu.dataset.after = formatLifeDate(hitStar.date);
      lineMenu.dataset.before = next ? formatLifeDate(next.date) : '';
      placeNear(lineMenu, event.clientX, event.clientY);
      lineEditor.hidden = true;
      return;
    }
    let best = null;
    for (let i = 1; i < lifeSamples.length; i++) {
      const a = lifeSamples[i - 1];
      const b = lifeSamples[i];
      const dx = b.x - a.x;
      const dy = b.y - a.y;
      const len = dx * dx + dy * dy || 1;
      const t = Math.min(1, Math.max(0, ((x - a.x) * dx + (y - a.y) * dy) / len));
      const px = a.x + dx * t;
      const py = a.y + dy * t;
      const dist = Math.hypot(x - px, y - py);
      if (!best || dist < best.dist) best = { dist: dist, segment: b.segment };
    }
    if (!best || best.dist > 16) { hideLinePopups(); return; }
    const through = (starNodes || []).map((item) => item.event).filter(Boolean).sort((a, b) => a.date - b.date);
    const left = through[best.segment];
    const right = through[best.segment + 1];
    if (!left || !right) return;
    event.preventDefault();
    const mid = new Date((left.date.getTime() + right.date.getTime()) / 2);
    const buttons = ['<button type="button" data-line-add="1">新增轨迹</button>'];
    if (left.type !== 'memory') buttons.push('<button type="button" data-line-edit="left">编辑「' + escapeHtml(left.title) + '」</button>');
    if (right.type !== 'memory') buttons.push('<button type="button" data-line-edit="right">编辑「' + escapeHtml(right.title) + '」</button>');
    lineMenu.innerHTML = buttons.join('');
    lineMenu.dataset.mid = String(mid.getTime());
    lineMenu.dataset.left = left.key;
    lineMenu.dataset.right = right.key;
    lineMenu.dataset.after = formatLifeDate(left.date);
    lineMenu.dataset.before = formatLifeDate(right.date);
    placeNear(lineMenu, event.clientX, event.clientY);
    lineEditor.hidden = true;
  });

  lineMenu.addEventListener('click', async (event) => {
    const add = event.target.closest('[data-line-add]') || event.target.closest('[data-node-add]');
    const edit = event.target.closest('[data-line-edit]');
    const remove = event.target.closest('[data-node-delete]');
    const through = (starNodes || []).map((item) => item.event);
    const upload = event.target.closest('[data-node-upload]');
    if (upload) {
      const input = document.getElementById('nodeMediaInput');
      input.dataset.node = lineMenu.dataset.node;
      hideLinePopups();
      input.click();
      return;
    }
    if (remove) {
      const node = through.find((item) => item.key === lineMenu.dataset.node);
      hideLinePopups();
      if (!node) return;
      const ok = confirm('删除「' + node.title + '」？前后的星星会自动连上。');
      if (!ok) return;
      const url = node.type === 'milestone' ? '/api/milestones/' + node.key.slice(10) : '/api/events/' + node.key.slice(6);
      const res = await fetch(url, { method: 'DELETE' });
      if (!res.ok) {
        alert('没有删掉');
        return;
      }
      loadAllData();
      return;
    }
    if (add) {
      openLineEditor('add', null, new Date(Number(lineMenu.dataset.mid)), lineMenu.getBoundingClientRect().left, lineMenu.getBoundingClientRect().top);
      return;
    }
    if (!edit) return;
    const key = edit.dataset.lineEdit === 'left' ? lineMenu.dataset.left : lineMenu.dataset.right;
    const node = through.find((item) => item.key === key);
    if (!node) return;
    if (node.key.indexOf('event-') === 0) {
      openLineEditor('edit', node, node.date, lineMenu.getBoundingClientRect().left, lineMenu.getBoundingClientRect().top);
      return;
    }
    hideLinePopups();
    openStarEditor(node);
  });

  lineEditor.addEventListener('submit', async (event) => {
    event.preventDefault();
    event.stopPropagation();
    const saveBtn = lineEditor.querySelector('button[type="submit"]');
    if (saveBtn.disabled) return;
    const day = document.getElementById('lineDate').value;
    const after = lineEditor.dataset.after || '';
    const before = lineEditor.dataset.before || '';
    if (!lineEditId && after && day <= after) {
      document.getElementById('lineEditorStatus').textContent = '日期必须晚于前一段 ' + after;
      return;
    }
    if (!lineEditId && before && day >= before) {
      document.getElementById('lineEditorStatus').textContent = '日期必须早于后一段 ' + before;
      return;
    }
    saveBtn.disabled = true;
    const body = {
      title: document.getElementById('lineName').value.trim(),
      category: 'other',
      event_date: document.getElementById('lineDate').value,
      summary: document.getElementById('lineSummary').value.trim() || null,
      emotion: 'unspecified',
      person_ids: []
    };
    const res = await fetch(lineEditId ? '/api/events/' + lineEditId : '/api/events', {
      method: lineEditId ? 'PUT' : 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      document.getElementById('lineEditorStatus').textContent = (Array.isArray(data.detail) ? data.detail.map((item) => item.msg).join(' ') : data.detail) || '没有保存';
      saveBtn.disabled = false;
      return;
    }
    hideLinePopups();
    saveBtn.disabled = false;
    loadAllData();
  });
  document.getElementById('lineCancel').addEventListener('click', hideLinePopups);
  document.getElementById('nodeMediaInput').addEventListener('change', async (event) => {
    const input = event.target;
    if (!input.files || !input.files.length) return;
    const body = new FormData();
    body.append('node_key', input.dataset.node || '');
    for (const file of input.files) body.append('files', file);
    const res = await fetch('/api/nodes/media', { method: 'POST', body: body });
    const data = await res.json().catch(() => ({}));
    input.value = '';
    if (!res.ok) {
      alert(data.detail || '没有上传');
      return;
    }
    alert('已记下 ' + data.saved + ' 个图片或视频。' + ((data.errors && data.errors[0]) ? ' ' + data.errors[0] : ''));
    loadAllData();
  });
  document.addEventListener('mousedown', (event) => {
    if (event.target.closest('#lineMenu') || event.target.closest('#lineEditor')) return;
    hideLinePopups();
  });

  async function showMemory(node) {
    const sheet = document.getElementById('memorySheet');
    if (!sheet || !node) return;
    sheet.hidden = false;
    sheet.dataset.key = node.key;
    document.getElementById('memoryTitle').textContent = node.title || '';
    const found = node.key.indexOf('event-') === 0
      ? (latestEvents || []).find((item) => item.id === Number(node.key.slice(6)))
      : null;
    const when = node.date ? formatLifeDate(node.date) : '';
    document.getElementById('memoryText').textContent = [when, found && found.summary, found && found.insight].filter(Boolean).join(' · ');
    const box = document.getElementById('memoryMedia');
    box.innerHTML = '';
    const res = await fetch('/api/nodes/' + encodeURIComponent(node.key) + '/media');
    if (!res.ok) return;
    const files = await res.json();
    if (!files.length) {
      box.innerHTML = '<span class="hint">这段还没有照片或视频。</span>';
      return;
    }
    files.forEach((file) => {
      const src = '/api/media/file?path=' + encodeURIComponent(file.path);
      const el = file.file_type === 'video' ? document.createElement('video') : document.createElement('img');
      el.src = src;
      if (file.file_type === 'video') el.controls = true;
      const label = file.time_confidence === 'unknown' ? '未知时间' : (file.time_confidence === 'inferred' ? '推测时间' : '拍摄时间');
      el.title = label + (file.when ? ' ' + file.when : '');
      box.appendChild(el);
    });
  }
  const memoryClose = document.getElementById('memoryClose');
  const memoryEdit = document.getElementById('memoryEdit');
  if (memoryClose) memoryClose.addEventListener('click', () => { document.getElementById('memorySheet').hidden = true; });
  if (memoryEdit) memoryEdit.addEventListener('click', () => {
    const key = document.getElementById('memorySheet').dataset.key;
    const node = (starNodes || []).map((item) => item.event).find((item) => item && item.key === key);
    if (node) openStarEditor(node);
  });

  function openStarEditor(node) {
    if (!node || !editorDrawer) return;
    setEditorOpen(true);
    const reveal = (element) => {
      const box = element && element.closest('details');
      if (box) box.open = true;
    };
    if (node.type === 'birth' || node.type === 'death') {
      reveal(profileName);
      profileName.focus();
      return;
    }
    if (node.key.indexOf('event-') === 0) {
      const found = (latestEvents || []).find((item) => item.id === Number(node.key.slice(6)));
      if (!found) return;
      editingEventId = found.id;
      eventTitle.value = found.title || '';
      eventCategory.value = found.category || 'other';
      eventDate.value = (found.event_date || '').slice(0, 10);
      eventEnd.value = (found.end_date || '').slice(0, 10);
      eventEmotion.value = found.emotion || 'unspecified';
      eventPlace.value = found.place_name || '';
      eventSummary.value = found.summary || '';
      eventInsight.value = found.insight || '';
      addEventBtn.textContent = '保存修改';
      reveal(eventTitle);
      eventPersonChoices.querySelectorAll('input').forEach((input) => {
        input.checked = (found.persons || []).some((person) => String(person.id) === input.value);
      });
      eventTitle.focus();
      return;
    }
    if (node.key.indexOf('milestone-') === 0) {
      const found = (latestMilestones || []).find((item) => item.id === Number(node.key.slice(10)));
      if (!found) return;
      editingMilestoneId = found.id;
      milestoneTitle.value = found.title || '';
      milestoneCategory.value = found.category || 'other';
      milestoneStart.value = (found.start_date || '').slice(0, 10);
      milestoneEnd.value = (found.end_date || '').slice(0, 10);
      milestoneDesc.value = found.description || '';
      addMilestoneBtn.textContent = '保存修改';
      reveal(milestoneTitle);
      milestoneTitle.focus();
    }
  }

  const userChipName = document.getElementById('userChipName');
  const userChipMeta = document.getElementById('userChipMeta');
  const userMark = document.getElementById('userMark');
  const editProfileBtn = document.getElementById('editProfileBtn');
  const editorDrawer = document.getElementById('editorDrawer');
  const mediaDetails = document.getElementById('mediaDetails');

  function renderUserChip(profile) {
    const name = profile && profile.name ? String(profile.name).trim() : '';
    userChipName.textContent = name || '未填写';
    userMark.textContent = name ? name.slice(0, 1) : '我';
    if (!name) {
      userChipMeta.textContent = '点编辑填写';
      return;
    }
    const bits = [];
    if (profile.birth_date) bits.push(String(profile.birth_date).slice(0, 4) + ' 年生');
    if (profile.birth_place) bits.push(profile.birth_place);
    userChipMeta.textContent = bits.join(' · ') || '个人信息已收起';
  }

  function setEditorOpen(open) {
    editorDrawer.hidden = !open;
    editProfileBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
    editProfileBtn.textContent = open ? '收起' : '编辑';
  }

  profileBirthDate.addEventListener('change', () => {
    const draft = Object.assign({}, latestProfile || {}, {
      name: profileName.value.trim(),
      birth_date: profileBirthDate.value,
      birth_place: profileBirthPlace.value.trim(),
      death_date: profileDeathDate.value || null
    });
    renderStarrySky(draft, latestMilestones, latestEvents, latestAssets);
  });

  editProfileBtn.addEventListener('click', (event) => {
    event.stopPropagation();
    setEditorOpen(editorDrawer.hidden);
  });

  document.addEventListener('click', (event) => {
    if (editorDrawer.hidden) return;
    if (event.target.closest('.user-corner')) return;
    setEditorOpen(false);
  });

  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') setEditorOpen(false);
  });

  if (mediaDetails) {
    mediaDetails.addEventListener('toggle', () => {
      if (mediaDetails.open) ensureMap();
    });
  }

  milestonesList.addEventListener('click', async (event) => {
    const edit = event.target.closest('[data-edit-milestone]');
    const remove = event.target.closest('[data-delete-milestone]');
    if (edit) {
      const found = (latestMilestones || []).find((item) => String(item.id) === edit.dataset.editMilestone);
      if (!found) return;
      editingMilestoneId = found.id;
      milestoneTitle.value = found.title || '';
      milestoneCategory.value = found.category || 'other';
      milestoneStart.value = (found.start_date || '').slice(0, 10);
      milestoneEnd.value = (found.end_date || '').slice(0, 10);
      milestoneDesc.value = found.description || '';
      addMilestoneBtn.textContent = '保存修改';
      return;
    }
    if (!remove) return;
    if (!confirm('删除这个多年阶段？照片还在，只是不再归入它。')) return;
    await fetch('/api/milestones/' + remove.dataset.deleteMilestone, { method: 'DELETE' });
    loadAllData();
  });

  personsList.addEventListener('click', async (event) => {
    const edit = event.target.closest('[data-edit-person]');
    const remove = event.target.closest('[data-delete-person]');
    if (edit) {
      const found = (allPersons || []).find((item) => String(item.id) === edit.dataset.editPerson);
      if (!found) return;
      editingPersonId = found.id;
      personName.value = found.name || '';
      personRelation.value = found.relation_type || '其他';
      personNotes.value = found.notes || '';
      addPersonBtn.textContent = '保存修改';
      return;
    }
    if (!remove) return;
    if (!confirm('删除这位亲友？已经写下的经历还在，只是不再关联这个人。')) return;
    await fetch('/api/persons/' + remove.dataset.deletePerson, { method: 'DELETE' });
    loadAllData();
  });

  eventsList.addEventListener('click', (event) => {
    const edit = event.target.closest('[data-edit-event]');
    if (!edit) return;
    const found = (latestEvents || []).find((item) => String(item.id) === edit.dataset.editEvent);
    if (!found) return;
    editingEventId = found.id;
    eventTitle.value = found.title || '';
    eventCategory.value = found.category || 'other';
    eventDate.value = (found.event_date || '').slice(0, 10);
    eventEnd.value = (found.end_date || '').slice(0, 10);
    eventEmotion.value = found.emotion || 'unspecified';
    eventPlace.value = found.place_name || '';
    eventSummary.value = found.summary || '';
    eventInsight.value = found.insight || '';
    addEventBtn.textContent = '保存修改';
    eventPersonChoices.querySelectorAll('input').forEach((input) => {
      input.checked = (found.persons || []).some((person) => String(person.id) === input.value);
    });
  });

  timelineContainer.addEventListener('click', async (event) => {
    const link = event.target.closest('[data-link-asset]');
    if (link) {
      const select = link.parentElement.querySelector('select');
      if (select && select.value) window.linkPersonToAsset(decodeURIComponent(link.dataset.linkAsset), select.id);
      return;
    }
    const remove = event.target.closest('[data-remove-asset]');
    if (remove) {
      if (!confirm('从记录里移除？原文件不会被删除。')) return;
      await fetch('/api/assets', { method: 'DELETE', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ path: decodeURIComponent(remove.dataset.removeAsset) }) });
      loadAllData();
      return;
    }
    const unlink = event.target.closest('[data-unlink-person]');
    if (unlink) {
      await fetch('/api/asset-person', { method: 'DELETE', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ asset_path: decodeURIComponent(unlink.dataset.asset), person_id: Number(unlink.dataset.unlinkPerson) }) });
      loadAllData();
    }
  });

  timelineContainer.addEventListener('change', async (event) => {
    const select = event.target.closest('[data-stage-for]');
    if (!select) return;
    await fetch('/api/assets/milestone', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path: decodeURIComponent(select.dataset.stageFor), milestone_id: select.value ? Number(select.value) : null })
    });
    loadAllData();
  });

  const searchForm = document.getElementById('searchForm');
  const searchInput = document.getElementById('searchInput');
  const searchResults = document.getElementById('searchResults');
  if (searchForm) {
    searchForm.addEventListener('submit', async (event) => {
      event.preventDefault();
      const query = searchInput.value.trim();
      if (!query) return;
      const res = await fetch('/api/search?q=' + encodeURIComponent(query));
      const rows = await res.json();
      const labels = { milestone: '多年阶段', event: '一段经历', person: '亲友', asset: '媒体' };
      searchResults.hidden = false;
      searchResults.innerHTML = rows.length ? rows.map((row) => `<button type="button" class="event-row" data-jump-kind="${row.kind}" data-jump-id="${escapeHtml(String(row.id))}" data-jump-node="${escapeHtml(row.node_key || '')}"><span class="tag-pill">${labels[row.kind] || row.kind}</span> <strong>${escapeHtml(row.title)}</strong><div class="event-meta">${escapeHtml(row.when || '')} ${escapeHtml(row.detail || '')}</div></button>`).join('') + '<button type="button" id="closeSearch">关闭</button>' : '<p class="hint">没有找到。未知时间的照片不会被猜成某一天。</p><button type="button" id="closeSearch">关闭</button>';
      searchResults.querySelectorAll('[data-jump-kind]').forEach((button) => {
        button.addEventListener('click', () => {
          const kind = button.dataset.jumpKind;
          const id = button.dataset.jumpId;
          let key = button.dataset.jumpNode || null;
          if (!key && kind === 'event') key = 'event-' + id;
          if (!key && kind === 'milestone') key = 'milestone-' + id;
          if (!key && kind === 'profile') key = 'birth';
          const node = (starNodes || []).map((item) => item.event).find((item) => item && item.key === key);
          searchResults.hidden = true;
          if (node) {
            selectedStarKey = key;
            renderStarrySky(latestProfile, latestMilestones, latestEvents, latestAssets);
            showMemory(node);
          }
        });
      });
      const close = document.getElementById('closeSearch');
      if (close) close.addEventListener('click', () => { searchResults.hidden = true; });
    });
  }

  const exportBtn = document.getElementById('exportBtn');
  const importBtn = document.getElementById('importBtn');
  const importFile = document.getElementById('importFile');
  if (exportBtn) {
    exportBtn.addEventListener('click', async () => {
      const res = await fetch('/api/backup.zip');
      const data = await res.json();
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'bygone-backup.zip';
      link.click();
      URL.revokeObjectURL(url);
    });
  }
  if (importBtn && importFile) {
    importBtn.addEventListener('click', () => importFile.click());
    importFile.addEventListener('change', async () => {
      const file = importFile.files && importFile.files[0];
      importFile.value = '';
      if (!file) return;
      if (!confirm('用这份备份覆盖当前记录？原照片不会被改动。')) return;
      const isZip = /\.zip$/i.test(file.name);
      const res = isZip
        ? await fetch('/api/backup.zip', { method: 'POST', body: (() => { const body = new FormData(); body.append('file', file); return body; })() })
        : await fetch('/api/backup', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(JSON.parse(await file.text())) });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        alert(data.detail || '恢复失败');
        return;
      }
      loadAllData();
    });
  }


  async function loadUsers() {
    const box = document.getElementById('userAdminList');
    if (!box) return;
    const res = await fetch('/api/users');
    if (!res.ok) return;
    const users = await res.json();
    box.innerHTML = users.map((user) => `<div class="event-row"><div><strong>${escapeHtml(user.username)}</strong> ${(user.roles || []).indexOf('admin') >= 0 ? '<span class="tag-pill">管理员</span>' : '<span class="tag-pill">普通用户</span>'}</div>
      <div class="row-actions"><button type="button" data-role-user="${user.id}" data-role="${(user.roles || []).indexOf('admin') >= 0 ? 'member' : 'admin'}">${(user.roles || []).indexOf('admin') >= 0 ? '改为普通用户' : '设为管理员'}</button>
      <button type="button" data-reset-user="${user.id}">重设密码</button>
      <button type="button" data-delete-user="${user.id}">删除</button></div></div>`).join('');
  }
  const createUserBtn = document.getElementById('createUserBtn');
  const userAdminList = document.getElementById('userAdminList');
  if (createUserBtn) {
    createUserBtn.addEventListener('click', async () => {
      const status = document.getElementById('adminStatus');
      const res = await fetch('/api/users', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          username: document.getElementById('newUserName').value.trim(),
          password: document.getElementById('newUserPassword').value
        })
      });
      const data = await res.json().catch(() => ({}));
      status.textContent = res.ok ? '已新建用户。' : (data.detail || '没有建成');
      if (res.ok) {
        document.getElementById('newUserName').value = '';
        document.getElementById('newUserPassword').value = '';
        loadUsers();
      }
    });
  }
  if (userAdminList) {
    userAdminList.addEventListener('click', async (event) => {
      const roleBtn = event.target.closest('[data-role-user]');
      const reset = event.target.closest('[data-reset-user]');
      if (roleBtn) {
        const res = await fetch('/api/users/' + roleBtn.dataset.roleUser + '/role', {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ role: roleBtn.dataset.role })
        });
        const data = await res.json().catch(() => ({}));
        status.textContent = res.ok ? '角色已更新。' : (data.detail || '没有改成');
        if (res.ok) loadUsers();
        return;
      }
      const remove = event.target.closest('[data-delete-user]');
      const status = document.getElementById('adminStatus');
      if (reset) {
        const password = prompt('输入新密码，至少 6 位');
        if (!password) return;
        const res = await fetch('/api/users/' + reset.dataset.resetUser + '/password', {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ password: password })
        });
        const data = await res.json().catch(() => ({}));
        status.textContent = res.ok ? '密码已重设。' : (data.detail || '没有改成');
        return;
      }
      if (!remove) return;
      if (!confirm('删除这个用户及其全部记录？原照片文件不会被删除。')) return;
      const res = await fetch('/api/users/' + remove.dataset.deleteUser, { method: 'DELETE' });
      const data = await res.json().catch(() => ({}));
      status.textContent = res.ok ? '已删除。' : (data.detail || '没有删掉');
      if (res.ok) loadUsers();
    });
  }

  async function loadShares() {
    const box = document.getElementById('shareList');
    if (!box) return;
    const res = await fetch('/api/shares');
    if (!res.ok) return;
    const rows = await res.json();
    box.innerHTML = rows.map((row) => {
      const who = row.visibility === 'public' ? '公开' : ('只给 ' + (row.username || '指定用户'));
      const range = row.start_date || row.end_date ? ((row.start_date || '起始') + ' ~ ' + (row.end_date || '现在')) : '全部轨迹';
      const link = location.origin + '/?share=' + encodeURIComponent(row.token);
      return '<div class="event-row"><div><strong>' + escapeHtml(who) + '</strong><div class="event-meta">' + escapeHtml(range) + '<br>' + escapeHtml(link) + '</div></div><button type="button" data-stop-share="' + row.id + '">取消</button></div>';
    }).join('');
  }
  async function loadFriends() {
    const list = document.getElementById('friendList');
    const select = document.getElementById('shareUsername');
    const res = await fetch('/api/friends');
    if (!res.ok) return;
    const rows = await res.json();
    if (list) {
      list.innerHTML = rows.map((row) => {
        const label = row.status === 'accepted' ? '已是好友' : (row.incoming ? '对方申请加你，同意后成为好友' : '已申请，等待对方同意');
        const action = row.status === 'pending' && row.incoming ? '<button type="button" data-accept-friend="' + row.id + '">同意</button>' : '';
        return '<div class="event-row"><div><strong>' + escapeHtml(row.username) + '</strong> <span class="tag-pill">' + label + '</span></div>' + action + '</div>';
      }).join('') || '<span class="hint">还没有好友。</span>';
    }
    if (select) {
      const current = select.value;
      select.innerHTML = '<option value="">选择好友</option>' + rows.filter((row) => row.status === 'accepted').map((row) => '<option value="' + escapeHtml(row.username) + '">' + escapeHtml(row.username) + '</option>').join('');
      select.value = current;
    }
  }
  const addFriendBtn = document.getElementById('addFriendBtn');
  const friendList = document.getElementById('friendList');
  if (addFriendBtn) {
    addFriendBtn.addEventListener('click', async () => {
      const status = document.getElementById('friendStatus');
      const res = await fetch('/api/friends', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: document.getElementById('friendName').value.trim() })
      });
      const data = await res.json().catch(() => ({}));
      status.textContent = res.ok ? '已发出申请，等对方同意。' : (data.detail || '没有加上');
      if (res.ok) loadFriends();
    });
  }
  if (friendList) {
    friendList.addEventListener('click', async (event) => {
      const button = event.target.closest('[data-accept-friend]');
      if (!button) return;
      const res = await fetch('/api/friends/' + button.dataset.acceptFriend + '/accept', { method: 'POST' });
      const data = await res.json().catch(() => ({}));
      const status = document.getElementById('friendStatus');
      if (status) status.textContent = res.ok ? '你们已经成为好友。' : (data.detail || '没有同意成功');
      loadFriends();
    });
  }
  const createShareBtn = document.getElementById('createShareBtn');
  const shareList = document.getElementById('shareList');
  if (createShareBtn) {
    createShareBtn.addEventListener('click', async () => {
      const status = document.getElementById('shareStatus');
      const res = await fetch('/api/shares', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          visibility: document.getElementById('shareVisibility').value,
          username: document.getElementById('shareUsername').value,
          start_date: document.getElementById('shareStart').value || null,
          end_date: document.getElementById('shareEnd').value || null
        })
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        status.textContent = data.detail || '没有分享出去';
        return;
      }
      status.textContent = '已生成。把链接发给对方即可。';
      loadShares();
    });
  }
  if (shareList) {
    shareList.addEventListener('click', async (event) => {
      const button = event.target.closest('[data-stop-share]');
      if (!button) return;
      await fetch('/api/shares/' + button.dataset.stopShare, { method: 'DELETE' });
      loadShares();
    });
  }
  const originalLoad = loadAllData;
  loadAllData = async function () {
    await originalLoad();
    if (!new URLSearchParams(location.search).get('share')) { loadShares(); loadFriends(); }
  };

  // Initial load
  loadAllData();
});


