"use strict";

(function() {
    "use strict";

    // --- Constants & State ---
    const API_BASE = "/api";
    let currentJobId = null;
    let currentSSE = null;
    let currentPollingInterval = null;
    let activeJobData = null;

    // --- DOM Elements ---
    const elements = {
        themeToggle: document.getElementById('theme-toggle'),
        healthBadge: document.getElementById('health-badge'),
        errorBanner: document.getElementById('error-banner'),
        errorMessage: document.getElementById('error-message'),
        errorDismiss: document.getElementById('error-dismiss'),
        urlInput: document.getElementById('url-input'),
        pasteBtn: document.getElementById('paste-btn'),
        fetchBtn: document.getElementById('fetch-btn'),
        validationMsg: document.getElementById('url-validation-msg'),
        stepOptions: document.getElementById('step-options'),
        stepProgress: document.getElementById('step-progress'),
        videoThumb: document.getElementById('video-thumb'),
        videoTitle: document.getElementById('video-title'),
        videoUploader: document.getElementById('video-uploader'),
        videoDuration: document.getElementById('video-duration'),
        durationWarning: document.getElementById('duration-warning'),
        fmtMp3: document.getElementById('fmt-mp3'),
        fmtMp4: document.getElementById('fmt-mp4'),
        qualitySelect: document.getElementById('quality-select'),
        qualityLabel: document.getElementById('quality-label'),
        mp3Options: document.getElementById('mp3-options'),
        mp4Options: document.getElementById('mp4-options'),
        convertBtn: document.getElementById('convert-btn'),
        stageLabel: document.getElementById('stage-label'),
        progressPercent: document.getElementById('progress-percent'),
        progressBarFill: document.getElementById('progress-bar-fill'),
        progressSpeed: document.getElementById('progress-speed'),
        progressEta: document.getElementById('progress-eta'),
        cancelBtn: document.getElementById('cancel-btn'),
        resultActions: document.getElementById('result-actions'),
        downloadLink: document.getElementById('download-link'),
        fileMeta: document.getElementById('file-meta'),
        convertAnotherBtn: document.getElementById('convert-another-btn'),
        historySection: document.getElementById('history-section'),
        historyList: document.getElementById('history-list'),
        clearHistoryBtn: document.getElementById('clear-history-btn')
    };

    // --- Initialization ---
    function init() {
        // Theme
        const savedTheme = localStorage.getItem('theme') || 'dark';
        document.documentElement.setAttribute('data-theme', savedTheme);
        
        // Icons (Lucide)
        if (window.lucide) window.lucide.createIcons();

        // Health Check
        fetch(API_BASE + '/health')
            .then(r => r.json())
            .then(data => {
                if (data.ready) {
                    elements.healthBadge.textContent = "Ready";
                    elements.healthBadge.style.background = "var(--success-color)";
                } else {
                    elements.healthBadge.textContent = "Missing Deps";
                    elements.healthBadge.style.background = "var(--error-color)";
                    showError(`System Error: ${data.errors.join(', ')}`);
                }
            })
            .catch(() => showError("Failed to connect to backend."));

        // History
        renderHistory();

        // Event Listeners
        elements.themeToggle.addEventListener('click', toggleTheme);
        elements.pasteBtn.addEventListener('click', handlePaste);
        elements.fetchBtn.addEventListener('click', handleFetch);
        elements.fmtMp3.addEventListener('click', () => switchFormat('mp3'));
        elements.fmtMp4.addEventListener('click', () => switchFormat('mp4'));
        elements.convertBtn.addEventListener('click', handleConvert);
        elements.cancelBtn.addEventListener('click', handleCancel);
        elements.errorDismiss.addEventListener('click', hideError);
        elements.clearHistoryBtn.addEventListener('click', clearHistory);
        elements.convertAnotherBtn.addEventListener('click', resetUI);

        // Form submission
        document.getElementById('url-form').addEventListener('submit', (e) => {
            e.preventDefault();
            handleFetch();
        });
    }

    // --- Utilities ---
    function showError(msg) {
        elements.errorMessage.textContent = msg;
        elements.errorBanner.classList.remove('hidden');
    }

    function hideError() {
        elements.errorBanner.classList.add('hidden');
    }

    function toggleTheme() {
        const current = document.documentElement.getAttribute('data-theme');
        const next = current === 'dark' ? 'light' : 'dark';
        document.documentElement.setAttribute('data-theme', next);
        localStorage.setItem('theme', next);
        if (window.lucide) window.lucide.createIcons();
    }

    function formatDuration(sec) {
        if (!sec) return "00:00";
        const h = Math.floor(sec / 3600);
        const m = Math.floor((sec % 3600) / 60);
        const s = Math.floor(sec % 60);
        return `${h > 0 ? h + ':' : ''}${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
    }

    function formatBytes(bytes) {
        if (!bytes) return "0 B";
        const kb = bytes / 1024;
        return kb > 1024 ? `${(kb / 1024).toFixed(1)} MB` : `${kb.toFixed(1)} KB`;
    }

    function formatSpeed(bps) {
        if (!bps || bps <= 0) return "";
        return formatBytes(bps) + "/s";
    }

    function formatEta(sec) {
        if (!sec || sec <= 0) return "";
        return formatDuration(sec);
    }

    function validateYoutubeUrl(url) {
        try {
            const parsed = new URL(url.trim());
            const hosts = ["youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "music.youtube.com"];
            if (!["http", "https"].includes(parsed.protocol)) throw new Error();
            if (!hosts.includes(parsed.hostname)) throw new Error();

            let videoId = "";
            if (parsed.hostname === "youtu.be") {
                videoId = parsed.pathname.split("/")[1];
            } else {
                const params = new URLSearchParams(parsed.search);
                videoId = params.get("v");
                if (!videoId) {
                    const parts = parsed.pathname.split("/");
                    if (parts[1] === "shorts" || parts[1] === "live" || parts[1] === "embed") {
                        videoId = parts[2];
                    }
                }
            }

            if (!videoId || !/^[A-Za-z0-9_-]{11}$/.test(videoId)) throw new Error();
            return videoId;
        } catch (e) {
            return null;
        }
    }

    // --- Actions ---
    async function handlePaste() {
        try {
            const text = await navigator.clipboard.readText();
            elements.urlInput.value = text;
        } catch (err) {
            showError("Failed to read clipboard.");
        }
    }

    async function handleFetch() {
        const url = elements.urlInput.value.trim();
        elements.validationMsg.className = "validation-msg";
        elements.validationMsg.textContent = "";

        if (!validateYoutubeUrl(url)) {
            elements.validationMsg.textContent = "Please enter a valid YouTube URL.";
            elements.validationMsg.className = "validation-msg error";
            return;
        }

        try {
            elements.fetchBtn.disabled = true;
            elements.fetchBtn.innerHTML = `<i data-lucide="refresh-cw" class="animate-spin"></i> Fetching...`;
            
            const response = await fetch(API_BASE + '/info', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ url })
            });
            
            const data = await response.json();
            if (!response.ok) throw new Error(data.detail || "Failed to fetch info");

            renderPreview(data);
        } catch (err) {
            showError(err.message);
        } finally {
            elements.fetchBtn.disabled = false;
            elements.fetchBtn.innerHTML = `<span class="btn-text">Fetch Video Info</span><i data-lucide="refresh-cw"></i>`;
        }
    }

    function renderPreview(data) {
        elements.stepOptions.classList.remove('hidden');
        elements.videoThumb.src = data.thumbnail_url || "";
        elements.videoTitle.textContent = data.title;
        elements.videoUploader.textContent = data.uploader;
        elements.videoDuration.textContent = formatDuration(data.duration_seconds);
        
        data.exceeds_max_duration ? elements.durationWarning.classList.remove('hidden') : elements.durationWarning.classList.add('hidden');

        // Handle qualities
        elements.qualitySelect.innerHTML = "";
        if (data.available_mp4_heights.length > 0) {
            const sorted = [...new Set(data.available_mp4_heights)].sort((a, b) => b - a);
            sorted.forEach(h => {
                const opt = document.createElement('option');
                opt.value = h;
                opt.textContent = h + "p";
                elements.qualitySelect.appendChild(opt);
            });
            // Default to 1080 if available, else first
            elements.qualitySelect.selectedIndex = sorted.indexOf(1080) !== -1 ? sorted.indexOf(1080) : 0;
        } else {
            const opt = document.createElement('option');
            opt.value = "best";
            opt.textContent = "Best Quality";
            elements.qualitySelect.appendChild(opt);
        }

        switchFormat('mp3');
    }

    function switchFormat(fmt) {
        elements.fmtMp3.classList.toggle('active', fmt === 'mp3');
        elements.fmtMp4.classList.toggle('active', fmt === 'mp4');
        
        if (fmt === 'mp3') {
            elements.mp3Options.classList.remove('hidden');
            elements.mp4Options.classList.add('hidden');
        } else {
            elements.mp3Options.classList.add('hidden');
            elements.mp4Options.classList.remove('hidden');
        }
    }

    async function handleConvert() {
        const url = elements.urlInput.value.trim();
        const format = elements.fmtMp3.classList.contains('active') ? 'mp3' : 'mp4';
        const quality = elements.qualitySelect.value;
        const embedMetadata = elements.opt_embed_metadata?.checked ?? true;
        const embedThumbnail = elements.opt_embed_thumbnail?.checked ?? true;
        const h264Compatible = elements.opt_h264_compatible?.checked ?? true;

        try {
            const response = await fetch(API_BASE + '/jobs', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ url, format, quality, embed_metadata, embed_thumbnail, h264_compatible })
            });
            
            const data = await response.json();
            if (!response.ok) throw new Error(data.detail || "Failed to start job");

            currentJobId = data.job_id;
            activeJobData = data;
            startTracking();
        } catch (err) {
            showError(err.message);
        }
    }

    function startTracking() {
        elements.stepOptions.classList.add('hidden');
        elements.stepProgress.classList.remove('hidden');
        elements.convertBtn.disabled = true;
        elements.cancelBtn.disabled = false;

        // SSE
        currentSSE = new EventSource(`${API_BASE}/jobs/${currentJobId}/events`);
        
        currentSSE.onmessage = (e) => {
            const data = JSON.parse(e.data);
            updateProgressUI(data);
            if (["completed", "failed", "cancelled"].includes(data.status)) {
                if (data.status === "completed") showResult(data);
                stopTracking();
            }
        };

        currentSSE.onerror = () => {
            console.warn("SSE failed, falling back to polling");
            stopSSE();
            startPolling();
        };

        // Polling Fallback (initially inactive, triggered if SSE fails)
        function startPolling() {
            if (currentPollingInterval) return;
            currentPollingInterval = setInterval(async () => {
                try {
                    const r = await fetch(`${API_BASE}/jobs/${currentJobId}`);
                    const data = await r.json();
                    updateProgressUI(data);
                    if (["completed", "failed", "cancelled"].includes(data.status)) {
                        if (data.status === "completed") showResult(data);
                        stopTracking();
                    }
                } catch (e) {
                    console.error("Polling error", e);
                }
            }, 1500);
        }
    }

    function updateProgressUI(data) {
        activeJobData = data;
        elements.stageLabel.textContent = data.stage_label;
        elements.progressPercent.textContent = `${data.percent}%`;
        elements.progressBarFill.style.width = `${data.percent}%`;
        elements.progressSpeed.textContent = data.speed_bytes_per_sec ? formatSpeed(data.speed_bytes_per_sec) : "";
        elements.progressEta.textContent = data.eta_seconds ? formatEta(data.eta_seconds) : "";
    }

    function showResult(data) {
        elements.resultActions.classList.remove('hidden');
        elements.downloadLink.href = `${API_BASE}/jobs/${currentJobId}/file`;
        elements.downloadLink.setAttribute('download', data.download_filename);
        elements.fileMeta.textContent = `${data.file_size_bytes ? formatBytes(data.file_size_bytes) : "unknown"} | ${data.format.toUpperCase()}`;
        
        saveToHistory(data);
    }

    async function handleCancel() {
        if (!currentJobId) return;
        try {
            await fetch(`${API_BASE}/jobs/${currentJobId}`, { method: 'DELETE' });
        } catch (e) {
            console.error("Cancel request failed", e);
        }
        stopTracking();
    }

    function stopTracking() {
        if (currentSSE) {
            currentSSE.close();
            currentSSE = null;
        }
        if (currentPollingInterval) {
            clearInterval(currentPollingInterval);
            currentPollingInterval = null;
        }
        elements.cancelBtn.disabled = true;
        elements.convertBtn.disabled = false;
    }

    function stopSSE() {
        if (currentSSE) {
            currentSSE.close();
            currentSSE = null;
        }
        startPolling();
    }

    function resetUI() {
        currentJobId = null;
        activeJobData = null;
        elements.stepOptions.classList.remove('hidden');
        elements.stepProgress.classList.add('hidden');
        elements.resultActions.classList.add('hidden');
        elements.convertBtn.disabled = false;
        elements.cancelBtn.disabled = true;
        elements.urlInput.value = "";
    }

    // --- History ---
    function saveToHistory(data) {
        let history = JSON.parse(localStorage.getItem('history') || "[]");
        const entry = {
            id: data.job_id,
            title: data.title,
            format: data.format,
            quality: data.quality,
            size: data.file_size_bytes,
            time: Date.now()
        };
        history.unshift(entry);
        history = history.slice(0, 10);
        localStorage.setItem('history', JSON.stringify(history));
        renderHistory();
    }

    function renderHistory() {
        const history = JSON.parse(localStorage.getItem('history') || "[]");
        if (history.length > 0) {
            elements.historySection.classList.remove('hidden');
            elements.historyList.innerHTML = "";
            history.forEach(item => {
                const li = document.createElement('li');
                const titleEl = document.createElement('span');
                titleEl.textContent = item.title || "Untitled";
                li.appendChild(titleEl);
                
                const link = document.createElement('a');
                link.href = `${API_BASE}/jobs/${item.id}/file`;
                link.textContent = `[Download ${item.format}]`;
                link.style.marginLeft = "10px";
                link.style.fontSize = "0.8rem";
                link.style.color = "var(--accent-color)";
                li.appendChild(link);
                
                elements.historyList.appendChild(li);
            });
        } else {
            elements.historySection.classList.add('hidden');
        }
    }

    function clearHistory() {
        localStorage.removeItem('history');
        renderHistory();
    }

    // Initialize
    init();

})();
