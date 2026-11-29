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
  const scanStatus = document.getElementById('scanStatus');
  const timelineContainer = document.getElementById('timelineContainer');

  // Starry Canvas
  const canvas = document.getElementById('starryCanvas');
  const ctx = canvas.getContext('2d');
  const tooltip = document.getElementById('starTooltip');

  // Drawn birth symbol only. Not a photograph of the user.
  let skyTime = 0;
  let skyLoopId = 0;
  let skyHasBirth = false;
  let skyDrag = null;
  let skyLayout = null;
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

  function resizeCanvas() {
    renderStarrySky(latestProfile, latestMilestones, latestEvents, latestAssets);
  }
  window.addEventListener('resize', resizeCanvas);
  resizeCanvas();

  async function loadAllData() {
    try {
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

      // 2. Load Milestones
      const mRes = await fetch('/api/milestones');
      const milestones = await mRes.json();
      renderMilestones(milestones);

      // 3. Load Persons
      const persRes = await fetch('/api/persons');
      allPersons = await persRes.json();
      renderPersons(allPersons);

      // 4. Load life events
      const eventRes = await fetch('/api/events');
      const lifeEvents = await eventRes.json();
      renderEvents(lifeEvents);

      // 5. Load Assets & Timeline
      const assetsRes = await fetch('/api/assets');
      const assets = await assetsRes.json();
      renderTimeline(assets);

      // 6. Load Map Data
      const mapRes = await fetch('/api/map');
      const mapData = await mapRes.json();
      renderMap(mapData);

      // 7. Render the time-axis constellation
      renderStarrySky(profile, milestones, lifeEvents, assets);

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
      const res = await fetch('/api/milestones', {
        method: 'POST',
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
    let html = '<strong>已设定的生命里程碑：</strong><div style="display: flex; flex-wrap: wrap; gap: 8px; margin-top: 6px;">';
    milestones.forEach(m => {
      html += `<span class="tag-pill">📌 [${m.category}] ${m.title} (${m.start_date} ~ ${m.end_date || '至今'})</span>`;
    });
    html += '</div>';
    milestonesList.innerHTML = html;
  }

  // Person Add
  addPersonBtn.addEventListener('click', async () => {
    if (!personName.value) {
      alert('请填写姓名');
      return;
    }
    try {
      const res = await fetch('/api/persons', {
        method: 'POST',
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
    let html = '<strong>同行的亲友网络：</strong><div style="display: flex; flex-wrap: wrap; gap: 8px; margin-top: 6px;">';
    persons.forEach(p => {
      html += `<span class="tag-pill">👤 ${p.name} (${p.relation_type})${p.notes ? ' - ' + p.notes : ''}</span>`;
    });
    html += '</div>';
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
        <button type="button" data-delete-event="${event.id}">撤回</button>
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
      const res = await fetch('/api/events', {
        method: 'POST',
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
      eventStatus.textContent = '已放到星空上。';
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
      html += `<div class="timeline-date-header">📅 ${date} (${grouped[date].length} 个文件)</div>`;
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
            personsHtml += `<span class="tag-pill">${pr.name} (${pr.relation_type})</span>`;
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
          <button onclick="linkPersonToAsset('${asset.path.replace(/'/g, "\\'")}', 'select-person-${btoa(asset.path).replace(/[^a-zA-Z0-9]/g, '')}')" style="font-size: 11px; padding: 2px 8px; background: var(--accent-color); color: #0f172a; border: none; border-radius: 4px; cursor: pointer; font-weight: 600;">关联</button>
        </div>`;

        html += `
          <div class="asset-card">
            <div class="asset-info">
              <div><strong>类型:</strong> ${asset.file_type}</div>
              <div><strong>拍摄时间:</strong> ${asset.shooting_time || '无'}</div>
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
      detail.innerHTML = '<span class="hint">拖动时出生和经历的日期先不动，底部时间轴跟着走。松手后才保存到落下的位置。灰色小星不能拖。</span>';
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

    ctx.fillStyle = '#ffffff';
    for (let i = 0; i < 80; i++) {
      const x = (Math.sin(i * 12.9898) * 0.5 + 0.5) * width;
      const y = (Math.cos(i * 78.233) * 0.5 + 0.5) * (height - 36);
      const radius = i % 5 === 0 ? 1.3 : 0.7;
      ctx.globalAlpha = 0.22 + (i % 7) * 0.07;
      ctx.beginPath();
      ctx.arc(x, y, radius, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.globalAlpha = 1;

    const nodes = buildStarEvents(profile, milestones, lifeEvents, assets);
    starNodes = [];
    if (nodes.length === 0) {
      ctx.fillStyle = '#94a3b8';
      ctx.font = '14px sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText('先写下出生日期或一段经历，星星会按真实时间出现。', width / 2, height / 2);
      skyHasBirth = false;
      if (!options.live) renderStarDetail(null);
      return;
    }

    const dayMs = 86400000;
    const times = nodes.map((node) => node.date.getTime());
    let dataStart = Math.min.apply(null, times);
    let dataEnd = Math.max.apply(null, times);
    if (dataEnd <= dataStart) dataEnd = dataStart + dayMs * 30;
    const dataSpan = Math.max(dataEnd - dataStart, dayMs * 18);
    const fittedPad = dataSpan * 0.22;
    let start = dataStart - fittedPad;
    let end = dataEnd + fittedPad;
    if (skyDrag && skyDrag.view) {
      start = skyDrag.view.start;
      end = skyDrag.view.end;
    }
    const span = Math.max(dayMs, end - start);
    let axisStart = start;
    let axisEnd = end;
    if (skyDrag && skyDrag.axis) {
      axisStart = skyDrag.axis.start;
      axisEnd = skyDrag.axis.end;
    }
    const axisSpan = Math.max(dayMs, axisEnd - axisStart);

    const caption = document.querySelector('.sky-caption');
    const header = document.querySelector('header');
    const captionSpace = (caption ? caption.offsetHeight : 132) + 52;
    const headerSpace = (header ? header.offsetHeight : 72) + 16;
    const padX = Math.max(92, Math.min(140, width * 0.1));
    const axisY = Math.max(height * 0.58, height - captionSpace);
    const usableWidth = Math.max(1, width - padX * 2);
    const skyTop = headerSpace + 20;
    const skyBottom = Math.max(skyTop + 150, axisY - 64);
    const midY = (skyTop + skyBottom) / 2;
    const rise = Math.max(64, Math.min(150, (skyBottom - skyTop) * 0.38));

    const timeRatio = (time) => Math.min(1, Math.max(0, (time - start) / span));
    const xAt = (time) => padX + timeRatio(time) * usableWidth;
    const yAt = (time) => {
      const ratio = timeRatio(time);
      const eased = ratio * 0.84 + (1 - Math.cos(ratio * Math.PI)) * 0.08;
      return midY + rise / 2 - eased * rise;
    };
    const axisRatio = (time) => Math.min(1, Math.max(0, (time - axisStart) / axisSpan));
    const xAtAxis = (time) => padX + axisRatio(time) * usableWidth;
    skyLayout = { padX: padX, plotRight: padX + usableWidth, axisY: axisY, start: start, end: end, span: span };

    const placed = nodes.map((node) => ({
      node,
      ratio: timeRatio(node.date.getTime()),
      x: xAt(node.date.getTime()),
      y: yAt(node.date.getTime())
    }));

    const spreadGroup = (group) => {
      if (group.length < 2) return;
      const mid = (group.length - 1) / 2;
      group.forEach((point, index) => {
        point.y = Math.max(skyTop, Math.min(skyBottom, point.y + (index - mid) * 28));
      });
    };
    let group = [];
    placed.forEach((point) => {
      if (!group.length || Math.abs(point.x - group[group.length - 1].x) < 36) group.push(point);
      else {
        spreadGroup(group);
        group = [point];
      }
    });
    spreadGroup(group);

    if (skyDrag && skyDrag.pointerX != null) {
      const active = placed.filter((point) => point.node.key === skyDrag.key)[0];
      if (active) {
        active.x = skyDrag.pointerX;
        const ratio = Math.min(1, Math.max(0, (skyDrag.previewTime - axisStart) / axisSpan));
        const eased = ratio * 0.84 + (1 - Math.cos(ratio * Math.PI)) * 0.08;
        active.y = midY + rise / 2 - eased * rise;
      }
    }

    ctx.strokeStyle = 'rgba(148, 163, 184, 0.28)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(padX, axisY);
    ctx.lineTo(width - padX, axisY);
    ctx.stroke();

    const ticks = [];
    const pushTick = (time, label) => {
      if (time < axisStart - dayMs || time > axisEnd + dayMs) return;
      ticks.push({ time: time, label: label });
    };
    if (axisSpan <= dayMs * 80) {
      const step = axisSpan <= dayMs * 24 ? 3 : axisSpan <= dayMs * 45 ? 5 : 10;
      const first = new Date(axisStart);
      first.setHours(0, 0, 0, 0);
      let yearShown = false;
      for (let time = first.getTime(); time <= axisEnd + dayMs * 0.2; time += step * dayMs) {
        const date = new Date(time);
        const month = String(date.getMonth() + 1).padStart(2, '0');
        const day = String(date.getDate()).padStart(2, '0');
        const label = yearShown ? (month + '-' + day) : (date.getFullYear() + '-' + month + '-' + day);
        yearShown = true;
        pushTick(time, label);
      }
    } else if (axisSpan <= dayMs * 800) {
      let year = new Date(axisStart).getFullYear();
      let month = new Date(axisStart).getMonth();
      while (new Date(year, month, 1).getTime() <= axisEnd) {
        const date = new Date(year, month, 1);
        const label = month === 0 ? String(year) : (year + '-' + String(month + 1).padStart(2, '0'));
        pushTick(date.getTime(), label);
        month += 1;
        if (month > 11) {
          month = 0;
          year += 1;
        }
      }
    } else {
      const firstYear = new Date(axisStart).getFullYear();
      const lastYear = new Date(axisEnd).getFullYear();
      const step = Math.max(1, Math.ceil(Math.max(1, lastYear - firstYear) / 8));
      for (let year = firstYear; year <= lastYear; year += step) {
        pushTick(new Date(year, 0, 1).getTime(), String(year));
      }
    }

    ctx.fillStyle = '#94a3b8';
    ctx.font = '11px sans-serif';
    ctx.textAlign = 'center';
    let lastTickX = -999;
    ticks.forEach((tick) => {
      const x = xAtAxis(tick.time);
      if (x < padX - 4 || x > width - padX + 4 || x - lastTickX < 56) return;
      lastTickX = x;
      ctx.fillText(tick.label, x, axisY + 18);
      ctx.beginPath();
      ctx.moveTo(x, axisY - 4);
      ctx.lineTo(x, axisY + 4);
      ctx.stroke();
    });

    function traceLifePath(points) {
      ctx.beginPath();
      ctx.moveTo(points[0].x, points[0].y);
      if (points.length === 2) {
        const dx = points[1].x - points[0].x;
        const dy = points[1].y - points[0].y;
        ctx.quadraticCurveTo(points[0].x + dx * 0.45, points[0].y + dy * 0.18, points[1].x, points[1].y);
        return;
      }
      for (let i = 0; i < points.length - 1; i++) {
        const p0 = points[Math.max(0, i - 1)];
        const p1 = points[i];
        const p2 = points[i + 1];
        const p3 = points[Math.min(points.length - 1, i + 2)];
        ctx.bezierCurveTo(
          p1.x + (p2.x - p0.x) / 6,
          p1.y + (p2.y - p0.y) / 6,
          p2.x - (p3.x - p1.x) / 6,
          p2.y - (p3.y - p1.y) / 6,
          p2.x,
          p2.y
        );
      }
    }

    if (placed.length > 1) {
      ctx.save();
      ctx.lineCap = 'round';
      ctx.lineJoin = 'round';
      ctx.setLineDash([]);
      traceLifePath(placed);
      ctx.strokeStyle = 'rgba(251, 191, 36, 0.16)';
      ctx.lineWidth = 6;
      ctx.stroke();
      traceLifePath(placed);
      ctx.strokeStyle = 'rgba(253, 230, 138, 0.88)';
      ctx.lineWidth = 1.8;
      ctx.stroke();
      ctx.restore();
    }

    if (skyDrag) {
      const active = placed.filter((point) => point.node.key === skyDrag.key)[0];
      if (active) {
        ctx.save();
        ctx.strokeStyle = 'rgba(248, 250, 252, 0.35)';
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(active.x, active.y);
        ctx.lineTo(active.x, axisY);
        ctx.stroke();
        const label = formatLifeDate(new Date(skyDrag.previewTime || active.node.date));
        ctx.font = '12px sans-serif';
        const boxW = ctx.measureText(label).width + 18;
        const boxX = Math.min(width - padX - boxW, Math.max(padX, active.x - boxW / 2));
        ctx.fillStyle = 'rgba(15, 23, 42, 0.94)';
        ctx.fillRect(boxX, axisY + 8, boxW, 22);
        ctx.fillStyle = '#f8fafc';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillText(label, boxX + boxW / 2, axisY + 19);
        ctx.restore();
      }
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
    if (!options.live) {
      renderStarDetail(nodes.find((node) => node.key === selectedStarKey) || null);
      if (skyHasBirth && !skyLoopId) skyLoopId = requestAnimationFrame(tickSky);
      if (!skyHasBirth && skyLoopId) {
        cancelAnimationFrame(skyLoopId);
        skyLoopId = 0;
      }
    }
  }

  function tickSky(now) {
    skyTime = now;
    renderStarrySky(latestProfile, latestMilestones, latestEvents, latestAssets, { live: true });
    if (skyHasBirth) skyLoopId = requestAnimationFrame(tickSky);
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
    return node && (node.type === 'birth' || node.type === 'death' || node.type === 'event' || node.type === 'milestone');
  }

  function applyStarDate(key, date) {
    const value = formatLifeDate(date);
    if ((key === 'birth' || key === 'death') && latestProfile) {
      if (key === 'birth') latestProfile.birth_date = value;
      else latestProfile.death_date = value;
    } else if (key.indexOf('event-') === 0) {
      const found = (latestEvents || []).find((item) => item.id === Number(key.slice(6)));
      if (found) found.event_date = value;
    } else if (key.indexOf('milestone-') === 0) {
      const found = (latestMilestones || []).find((item) => item.id === Number(key.slice(10)));
      if (found) found.start_date = value;
    }
    return value;
  }

  async function persistStarDate(key) {
    if ((key === 'birth' || key === 'death') && latestProfile) {
      await fetch('/api/profile', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: latestProfile.name || '',
          birth_date: latestProfile.birth_date || '',
          birth_place: latestProfile.birth_place || '',
          birth_lat: latestProfile.birth_lat ?? null,
          birth_lon: latestProfile.birth_lon ?? null,
          death_date: latestProfile.death_date || null
        })
      });
      if (key === 'birth') profileBirthDate.value = latestProfile.birth_date || '';
      if (key === 'death') profileDeathDate.value = latestProfile.death_date || '';
      renderUserChip(latestProfile);
    } else if (key.indexOf('event-') === 0) {
      const found = (latestEvents || []).find((item) => item.id === Number(key.slice(6)));
      if (!found) return;
      await fetch('/api/events/' + found.id, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ event_date: found.event_date })
      });
    } else if (key.indexOf('milestone-') === 0) {
      const found = (latestMilestones || []).find((item) => item.id === Number(key.slice(10)));
      if (!found) return;
      await fetch('/api/milestones/' + found.id, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ start_date: found.start_date })
      });
    }
    loadAllData();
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
      originX: mouseX,
      originTime: hit.event.date.getTime(),
      pointerX: mouseX,
      previewTime: hit.event.date.getTime(),
      view: { start: skyLayout.start, end: skyLayout.end },
      axis: { start: skyLayout.start, end: skyLayout.end }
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
    if (Math.abs(mouseX - skyDrag.originX) > 3) skyDrag.moved = true;
    if (!skyDrag.moved) return;
    const x = Math.min(skyLayout.plotRight, Math.max(skyLayout.padX, mouseX));
    const widthPx = Math.max(1, skyLayout.plotRight - skyLayout.padX);
    const msPerPx = Math.max(1, skyDrag.view.end - skyDrag.view.start) / widthPx;
    const pan = (x - skyDrag.originX) * msPerPx;
    const previewTime = skyDrag.originTime + pan;
    const dayMs = 86400000;
    let axisStart = skyDrag.view.start;
    let axisEnd = skyDrag.view.end;
    if (previewTime < axisStart + dayMs) axisStart = previewTime - dayMs * 3;
    if (previewTime > axisEnd - dayMs) axisEnd = previewTime + dayMs * 3;
    skyDrag.axis = { start: axisStart, end: axisEnd };
    skyDrag.pointerX = x;
    skyDrag.previewTime = previewTime;
    renderStarrySky(latestProfile, latestMilestones, latestEvents, latestAssets, { live: true });
  });

  canvas.addEventListener('pointerup', (event) => {
    if (!skyDrag || event.pointerId !== skyDrag.pointerId) return;
    const drag = skyDrag;
    skyDrag = null;
    canvas.style.cursor = 'default';
    if (!drag.moved) return;
    suppressStarClick = true;
    applyStarDate(drag.key, new Date(drag.previewTime));
    persistStarDate(drag.key);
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
  });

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

  // Initial load
  loadAllData();
});

