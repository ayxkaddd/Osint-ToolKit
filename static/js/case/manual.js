// Investigation page: adding something by hand (text, files, identifiers).

// ----------------- ADD MANUALLY -----------------

const MANUAL_FILES_MAX = 20;
const MANUAL_FILE_MAX_BYTES = 50 * 1024 * 1024;
let manualParent = null; // result id when adding to an existing result
let manualFiles = [];

// A number added by hand without its country code: picking one of the full numbers it
// could be saves it to that result (result_renderers.js noCountryCodeHtml)
window.manualPhonePicking = true;
document.addEventListener('click', async (event) => {
    const pick = event.target.closest('[data-manual-phone]');
    const resultId = pick && pick.closest('[data-result-id]')?.dataset.resultId;
    if (!resultId) return;
    pick.disabled = true;
    try {
        const response = await fetch(
            `/api/investigations/${investigationId}/results/${encodeURIComponent(resultId)}/identifiers`,
            {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    type: 'phone',
                    value: pick.dataset.manualPhone,
                    child_id: pick.closest('[data-manual-child]')?.dataset.manualChild || null,
                }),
            }
        );
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
        delete detailCache[resultId];
        entityState.loaded = false;
        await expandCard(resultId, true);
        showTemporaryNotification(`Saved ${data.value}`, 'success');
    } catch (e) {
        pick.disabled = false;
        showTemporaryNotification(`Could not save the number: ${e.message}`, 'error');
    }
});

function setupManualModal() {
    const input = document.getElementById('manualFiles');
    input.addEventListener('change', () => {
        addManualFiles([...input.files]);
        input.value = '';
    });
    const drop = document.getElementById('manualDrop');
    drop.addEventListener('dragover', (e) => {
        e.preventDefault();
        drop.classList.add('border-purple-500');
    });
    drop.addEventListener('dragleave', () => drop.classList.remove('border-purple-500'));
    drop.addEventListener('drop', (e) => {
        e.preventDefault();
        drop.classList.remove('border-purple-500');
        addManualFiles([...e.dataTransfer.files]);
    });
    // A screenshot pasted anywhere in the form becomes a file; pasted text goes to the field as usual
    document.getElementById('manualModal').addEventListener('paste', (e) => {
        const files = [...((e.clipboardData && e.clipboardData.files) || [])];
        if (!files.length) return;
        e.preventDefault();
        const stamp = new Date().toLocaleString().replace(/[/:]/g, '-');
        addManualFiles(
            files.map((f, i) =>
                f.name && f.name !== 'image.png'
                    ? f
                    : new File([f], `Screenshot ${stamp}${files.length > 1 ? ` (${i + 1})` : ''}.png`, { type: f.type })
            )
        );
    });
    document.getElementById('manualFileList').addEventListener('click', (e) => {
        const remove = e.target.closest('[data-remove-file]');
        if (!remove) return;
        manualFiles.splice(Number(remove.dataset.removeFile), 1);
        renderManualFiles();
    });
}

function addManualFiles(files) {
    for (const file of files) {
        if (manualFiles.length >= MANUAL_FILES_MAX) {
            showTemporaryNotification(`At most ${MANUAL_FILES_MAX} files at once`, 'error');
            break;
        }
        if (file.size > MANUAL_FILE_MAX_BYTES) {
            showTemporaryNotification(`${file.name} is too large (max 50 MB)`, 'error');
            continue;
        }
        manualFiles.push(file);
    }
    renderManualFiles();
}

function renderManualFiles() {
    document.getElementById('manualFileList').innerHTML = manualFiles
        .map(
            (f, i) => `
        <div class="flex items-center gap-2 bg-gray-950 border border-gray-800 rounded-lg px-3 py-1.5 text-sm">
            <i class="fas ${f.type.startsWith('image/') ? 'fa-image' : 'fa-file'} text-purple-300"></i>
            <span class="truncate flex-1 text-gray-200" title="${escapeAttr(f.name)}">${escapeHtml(f.name)}</span>
            <span class="text-xs text-gray-500 shrink-0">${escapeHtml(fileSize(f.size))}</span>
            <button type="button" data-remove-file="${i}" class="text-gray-500 hover:text-red-300" title="Remove"><i class="fas fa-times"></i></button>
        </div>`
        )
        .join('');
}

function openManualModal(parentId = null) {
    manualParent = parentId;
    manualFiles = [];
    ['manualTitle', 'manualSource', 'manualDate', 'manualUrl', 'manualText', 'manualIdentifiers'].forEach((id) => {
        document.getElementById(id).value = '';
    });
    const parent = parentId && allResults.find((r) => r.result_id === parentId);
    document.getElementById('manualModalTitle').textContent = parent
        ? `Add to ${moduleInfo(parent.service_name).name}${parent.target ? ` · ${parent.target}` : ''}`
        : 'Add manually';
    renderManualFiles();
    const modal = document.getElementById('manualModal');
    modal.classList.remove('hidden');
    modal.classList.add('flex');
    requestAnimationFrame(() => modal.classList.add('modal-open'));
    // unless a field was already clicked
    setTimeout(() => {
        if (!modal.contains(document.activeElement)) document.getElementById('manualTitle').focus();
    }, 50);
}

function closeManualModal() {
    const modal = document.getElementById('manualModal');
    modal.classList.remove('modal-open');
    setTimeout(() => {
        modal.classList.add('hidden');
        modal.classList.remove('flex');
    }, 150);
}

async function submitManualModal(event) {
    event.preventDefault();
    const form = new FormData();
    const fields = {
        title: 'manualTitle',
        source: 'manualSource',
        date: 'manualDate',
        url: 'manualUrl',
        text: 'manualText',
        identifiers: 'manualIdentifiers',
    };
    Object.entries(fields).forEach(([name, id]) => form.append(name, document.getElementById(id).value));
    if (manualParent) form.append('parent_result_id', manualParent);
    manualFiles.forEach((f) => form.append('files', f, f.name));
    const button = document.getElementById('manualSubmit');
    button.disabled = true;
    button.textContent = manualFiles.length ? 'Uploading…' : 'Saving…';
    try {
        const response = await fetch(`/api/investigations/${investigationId}/manual`, { method: 'POST', body: form });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${response.status}`);
        closeManualModal();
        delete detailCache[data.result_id];
        entityState.loaded = false;
        eventState.loaded = false;
        await reloadResults();
        const skipped = data.skipped || [];
        const noCode = (data.no_country_code || []).map((n) => n.typed);
        const problems = [
            skipped.length ? `Not recognised as identifiers: ${skipped.join(', ')}` : '',
            noCode.length ? `No country code (pick it in the result): ${noCode.join(', ')}` : '',
        ].filter(Boolean);
        showTemporaryNotification(
            problems.length ? `Saved. ${problems.join('. ')}` : 'Saved',
            problems.length ? 'info' : 'success'
        );
        history.replaceState(null, '', `#result-${encodeURIComponent(data.result_id)}`);
        openLinkedResult();
    } catch (e) {
        showTemporaryNotification(`Failed to save: ${e.message}`, 'error');
    } finally {
        button.disabled = false;
        button.textContent = 'Save';
    }
}
