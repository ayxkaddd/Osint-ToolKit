let dashboardInvestigations = [];
let dashboardSelectedInvestigationId = null;
let currentActiveInvestigationId = null;
// The status tab shown: active, completed or archived (#completed in the address opens that tab)
const STATUS_TABS = ['active', 'completed', 'archived'];
let dashboardStatusTab = STATUS_TABS.includes(location.hash.slice(1)) ? location.hash.slice(1) : 'active';

// Load investigations on page load
document.addEventListener('DOMContentLoaded', async function () {
    await fetchActiveInvestigationId();
    await loadDashboardInvestigations();

    // Setup search and status tabs
    const searchInput = document.getElementById('dashboardSearchInput');
    if (searchInput) {
        searchInput.addEventListener('input', filterDashboardInvestigations);
    }
    document
        .querySelectorAll('[data-status-tab]')
        .forEach((tab) => tab.addEventListener('click', () => switchStatusTab(tab.dataset.statusTab)));
    window.addEventListener('hashchange', () => {
        const tab = location.hash.slice(1);
        if (STATUS_TABS.includes(tab)) switchStatusTab(tab);
    });
});

// Right-click on a card: the same actions as in the header menu, plus edit and delete
document.addEventListener('contextmenu', (event) => {
    const card = event.target.closest('[data-investigation-card]');
    if (!card) return;
    const inv = dashboardInvestigations.find((i) => i.investigation_id === card.dataset.investigationCard);
    if (!inv) return;
    event.preventDefault();
    const pick = (then) => () => {
        dashboardSelectedInvestigationId = inv.investigation_id;
        then();
    };
    openContextMenu(
        event,
        [
            ...investigationMenuItems(inv),
            { divider: true },
            {
                label: 'Details',
                icon: 'fa-info-circle',
                onClick: () => openDashboardInvestigationDetails(inv.investigation_id),
            },
            { label: 'Edit', icon: 'fa-pen', onClick: pick(openEditDashboardInvestigationModal) },
            { label: 'Delete', icon: 'fa-trash', danger: true, onClick: pick(deleteDashboardInvestigation) },
        ],
        inv.name,
        card
    );
});

// Changed from a menu (status, recording): show it here too
document.addEventListener('investigation:updated', () => loadDashboardInvestigations());
document.addEventListener('investigation:changed', async () => {
    await fetchActiveInvestigationId();
    filterDashboardInvestigations();
});

function switchStatusTab(status) {
    dashboardStatusTab = status;
    history.replaceState(null, '', status === 'active' ? location.pathname : `#${status}`);
    filterDashboardInvestigations();
}

async function fetchActiveInvestigationId() {
    try {
        const response = await fetch('/api/investigations/current');
        const data = await response.json();
        if (data.status === 'success' && data.investigation_id) {
            currentActiveInvestigationId = data.investigation_id;
            localStorage.setItem('currentInvestigationId', currentActiveInvestigationId);
        } else {
            currentActiveInvestigationId = localStorage.getItem('currentInvestigationId');
        }
    } catch (e) {
        currentActiveInvestigationId = localStorage.getItem('currentInvestigationId');
    }
}

async function loadDashboardInvestigations() {
    try {
        const response = await fetch('/api/investigations/');
        const data = await response.json();

        if (data.status === 'success') {
            dashboardInvestigations = data.investigations;
            updateDashboardStatistics();
            filterDashboardInvestigations();
        }
        loadDashboardTrash();
    } catch (error) {
        console.error('Error loading investigations:', error);
        showDashboardNotification('Failed to load investigations', 'error');
    } finally {
        const loadingIndicator = document.getElementById('dashboardLoadingIndicator');
        const investigationsGrid = document.getElementById('dashboardInvestigationsGrid');

        if (loadingIndicator) loadingIndicator.classList.add('hidden');
        if (investigationsGrid) investigationsGrid.classList.remove('hidden');
    }
}

// Deleted investigations, results and notes, restorable for some days
async function loadDashboardTrash() {
    const section = document.getElementById('dashboardTrash');
    const list = document.getElementById('dashboardTrashList');
    if (!section || !list) return;
    let data;
    try {
        const response = await fetch('/api/investigations/trash');
        if (!response.ok) return;
        data = await response.json();
    } catch (error) {
        return; // the list is a convenience
    }
    section.classList.toggle('hidden', !data.items.length);
    document.getElementById('dashboardTrashDays').textContent = data.days;
    const about = (item) =>
        item.kind === 'case'
            ? resultsCountText(item.results_count)
            : `${item.kind === 'note' ? 'note' : moduleInfo(item.module || 'result').name} in ${item.investigation || 'Untitled'}`;
    list.innerHTML = data.items
        .map(
            (item) => `
        <li class="flex items-center justify-between gap-3 py-2 border-t border-gray-800 first:border-t-0">
            <div class="min-w-0">
                <span class="text-gray-200">${escapeHtml(item.name || 'Untitled')}</span>
                <span class="text-xs text-gray-500 ml-2">${escapeHtml(about(item))} · deleted ${escapeHtml(timeAgo(item.deleted_at))}</span>
            </div>
            <div class="flex items-center gap-1 shrink-0">
                <button type="button" data-click="restoreDashboardInvestigation" data-args="${clickArgs(item.trash_id)}" class="btn-ghost text-sm">
                    <i class="fas fa-rotate-left mr-1.5"></i>Restore
                </button>
                <button type="button" data-click="purgeFromTrash" data-args="${clickArgs(item.trash_id, item.name || 'Untitled')}" class="btn-ghost text-sm">
                    <i class="fas fa-trash-can mr-1.5"></i>Delete for good
                </button>
            </div>
        </li>`
        )
        .join('');
}

function resultsCountText(count) {
    return `${count || 0} result${count === 1 ? '' : 's'}`;
}

async function restoreDashboardInvestigation(trashId) {
    try {
        const response = await fetch(`/api/investigations/trash/${encodeURIComponent(trashId)}/restore`, {
            method: 'POST',
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
        const name = data.restored ? data.restored.name || 'Untitled' : data.investigation.name;
        showDashboardNotification(
            `Restored "${name}"${data.restored ? ` in "${data.investigation.name}"` : ''}`,
            'success'
        );
        await loadDashboardInvestigations();
        if (window.loadInvestigationsDropdown) window.loadInvestigationsDropdown();
    } catch (error) {
        showDashboardNotification(`Could not restore it: ${error.message}`, 'error');
    }
}

async function purgeFromTrash(trashId, name) {
    const sure = await appConfirm('Its data and files are removed from this computer. This cannot be undone.', {
        title: `Delete "${name}" for good?`,
        confirmLabel: 'Delete for good',
        danger: true,
    });
    if (!sure) return;
    try {
        const response = await fetch(`/api/investigations/trash/${encodeURIComponent(trashId)}`, { method: 'DELETE' });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
        showDashboardNotification('Deleted for good', 'success');
    } catch (error) {
        showDashboardNotification(`Could not delete it: ${error.message}`, 'error');
    }
    loadDashboardTrash();
}

// Import: a case exported from this toolkit (.zip with its files, or the .json)
function pickInvestigationImport() {
    document.getElementById('investigationImportInput')?.click();
}

document.getElementById('investigationImportInput')?.addEventListener('change', async (event) => {
    const file = event.target.files && event.target.files[0];
    event.target.value = '';
    if (!file) return;
    await importInvestigation(file);
});

async function importInvestigation(file, force = false) {
    showDashboardNotification(`Importing ${file.name}…`, 'info');
    try {
        const form = new FormData();
        form.append('file', file);
        const response = await fetch(`/api/investigations/import${force ? '?force=true' : ''}`, {
            method: 'POST',
            body: form,
        });
        const data = await response.json().catch(() => ({}));
        if (response.status === 409 && data.problems) {
            const shown = data.problems.slice(0, 12).map((p) => `  • ${p}`);
            if (data.problems.length > shown.length) shown.push(`  and ${data.problems.length - shown.length} more`);
            const sure = await appConfirm(`${data.detail}:\n${shown.join('\n')}`, {
                title: 'Import it anyway?',
                confirmLabel: 'Import anyway',
                danger: true,
            });
            if (sure) await importInvestigation(file, true);
            return;
        }
        if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
        showDashboardNotification(`Imported as "${data.investigation.name}"`, 'success');
        await loadDashboardInvestigations();
        if (window.loadInvestigationsDropdown) window.loadInvestigationsDropdown();
    } catch (error) {
        showDashboardNotification(`Import failed: ${error.message}`, 'error');
    }
}

function updateDashboardStatistics() {
    const total = dashboardInvestigations.length;
    const active = dashboardInvestigations.filter((inv) => inv.status === 'active').length;
    const totalResults = dashboardInvestigations.reduce((sum, inv) => sum + (inv.results_count || 0), 0);

    const totalEl = document.getElementById('dashboardTotalInvestigations');
    const activeEl = document.getElementById('dashboardActiveInvestigations');
    const resultsEl = document.getElementById('dashboardTotalResults');

    if (totalEl) totalEl.textContent = total;
    if (activeEl) activeEl.textContent = active;
    if (resultsEl) resultsEl.textContent = totalResults;
}

function displayDashboardInvestigations(investigations) {
    const listContainer = document.getElementById('dashboardInvestigationsList');
    const emptyState = document.getElementById('dashboardEmptyState');

    if (!listContainer || !emptyState) return;

    if (investigations.length === 0) {
        listContainer.innerHTML = '';
        const searching = Boolean(document.getElementById('dashboardSearchInput')?.value.trim());
        const firstCase = !dashboardInvestigations.length;
        document.getElementById('dashboardEmptyTitle').textContent = firstCase
            ? 'No investigations found'
            : searching
              ? 'Nothing matches the search'
              : `No ${dashboardStatusTab} investigations`;
        document.getElementById('dashboardEmptyText').textContent = firstCase
            ? 'Get started by creating your first investigation'
            : dashboardStatusTab === 'active'
              ? 'Create one, or reopen a completed one by setting its status back to active.'
              : `Investigations you mark as ${dashboardStatusTab} (Edit → Status) are kept here.`;
        // the create button belongs to the first-run state and the Active tab
        emptyState.querySelector('button')?.classList.toggle('hidden', !firstCase && dashboardStatusTab !== 'active');
        emptyState.classList.remove('hidden');
        emptyState.classList.add('flex');
        return;
    }

    emptyState.classList.add('hidden');
    emptyState.classList.remove('flex');

    listContainer.innerHTML = investigations
        .map((inv) => {
            const createdDate = new Date(inv.created_at);
            const formattedDate = createdDate.toLocaleDateString('en-US', {
                year: 'numeric',
                month: 'short',
                day: 'numeric',
            });

            const statusColors = {
                active: 'bg-green-900/50 text-green-200 border-green-700/50',
                completed: 'bg-blue-900/50 text-blue-200 border-blue-700/50',
                archived: 'bg-gray-800 text-gray-400 border-gray-700',
            };

            const statusColor = statusColors[inv.status] || statusColors['active'];
            const isCurrent = currentActiveInvestigationId && inv.investigation_id === currentActiveInvestigationId;

            return `
            <div class="bg-gray-900 border ${isCurrent ? 'border-purple-700/70' : 'border-gray-800'} rounded-lg overflow-hidden hover:border-purple-500/50 transition-colors cursor-pointer group flex flex-col justify-between"
                 data-investigation-card="${escapeAttr(inv.investigation_id)}" title="Right-click for more"
                 data-click="openDashboardInvestigationDetails" data-args="${clickArgs(inv.investigation_id)}">
                ${inv.picture_url ? `<div class="h-32 bg-gray-950 overflow-hidden"><img src="${escapeAttr(inv.picture_url)}" alt="" loading="lazy" class="w-full h-full object-cover"></div>` : ''}
                <div class="p-4 flex-1 flex flex-col justify-between">
                    <div>
                        <div class="flex items-center gap-2 mb-1">
                            <h3 class="font-semibold text-white group-hover:text-purple-300 transition-colors truncate flex-1">${escapeHtml(inv.name)}</h3>
                            ${isCurrent ? '<span class="tag shrink-0">Recording</span>' : ''}
                            <span class="tag border ${statusColor} shrink-0">${escapeHtml(inv.status)}</span>
                        </div>
                        ${inv.description ? `<p class="text-sm text-gray-400 line-clamp-2">${escapeHtml(inv.description)}</p>` : ''}
                    </div>

                    <div class="mt-4">
                        <div class="flex items-center justify-between text-xs text-gray-500 mb-3">
                            <span><span class="text-gray-300">${inv.results_count || 0}</span> results</span>
                            <span>${formattedDate}</span>
                        </div>

                        <!-- Action Buttons -->
                        <div class="grid grid-cols-2 gap-2">
                            <a href="/api/investigations/${encodeURIComponent(inv.investigation_id)}/view"
                               data-click="none"
                               class="btn-primary !py-1.5 !px-3 text-xs">
                                Results
                            </a>
                            ${
                                !isCurrent
                                    ? `
                                <button type="button" data-click="setActiveInvestigationDirectly" data-args="${clickArgs(inv.investigation_id)}"
                                    class="btn-secondary !py-1.5 !px-3 text-xs">
                                    <i class="fas fa-tower-broadcast w-3.5 text-[12px] text-center" aria-hidden="true"></i> Record here
                                </button>
                            `
                                    : `
                                <button type="button" data-click="openDashboardInvestigationDetails" data-args="${clickArgs(inv.investigation_id)}"
                                    class="btn-secondary !py-1.5 !px-3 text-xs">
                                    Details
                                </button>
                            `
                            }
                        </div>
                    </div>
                </div>
            </div>
        `;
        })
        .join('');
}

function filterDashboardInvestigations() {
    const searchInput = document.getElementById('dashboardSearchInput');
    if (!searchInput) return;
    const searchTerm = searchInput.value.toLowerCase();
    const statusOf = (inv) => (STATUS_TABS.includes(inv.status) ? inv.status : 'active');

    document.querySelectorAll('[data-status-tab]').forEach((tab) => {
        tab.classList.toggle('active', tab.dataset.statusTab === dashboardStatusTab);
    });
    document.querySelectorAll('[data-status-count]').forEach((badge) => {
        const count = dashboardInvestigations.filter((inv) => statusOf(inv) === badge.dataset.statusCount).length;
        badge.textContent = count || '';
    });

    const filtered = dashboardInvestigations.filter((inv) => {
        const matchesSearch =
            inv.name.toLowerCase().includes(searchTerm) ||
            (inv.description && inv.description.toLowerCase().includes(searchTerm));
        return matchesSearch && statusOf(inv) === dashboardStatusTab;
    });

    displayDashboardInvestigations(filtered);
}

function openDashboardInvestigationDetails(investigationId) {
    const investigation = dashboardInvestigations.find((inv) => inv.investigation_id === investigationId);
    if (!investigation) return;

    dashboardSelectedInvestigationId = investigationId;

    // Populate modal
    const nameEl = document.getElementById('dashboardModalInvestigationName');
    const descEl = document.getElementById('dashboardModalInvestigationDescription');
    const resultsCountEl = document.getElementById('dashboardModalResultsCount');

    if (nameEl) nameEl.textContent = investigation.name;
    if (descEl) descEl.textContent = investigation.description || 'No description provided.';
    if (resultsCountEl) resultsCountEl.textContent = investigation.results_count || 0;

    const statusColors = {
        active: 'bg-green-900/50 text-green-200 border border-green-700',
        completed: 'bg-blue-900/50 text-blue-200 border border-blue-700',
        archived: 'bg-gray-700 text-gray-300',
    };
    const statusElement = document.getElementById('dashboardModalInvestigationStatus');
    if (statusElement) {
        statusElement.textContent = investigation.status;
        statusElement.className = `text-xs px-2.5 py-1 rounded ${statusColors[investigation.status] || statusColors['active']}`;
    }

    const createdDate = new Date(investigation.created_at);
    const updatedDate = new Date(investigation.updated_at);

    const dateEl = document.getElementById('dashboardModalInvestigationDate');
    const createdEl = document.getElementById('dashboardModalCreatedDate');
    const updatedEl = document.getElementById('dashboardModalUpdatedDate');

    if (dateEl) dateEl.textContent = fmtDate(createdDate);
    if (createdEl)
        createdEl.textContent = createdDate.toLocaleDateString('en-US', {
            month: 'short',
            day: 'numeric',
            year: 'numeric',
        });
    if (updatedEl)
        updatedEl.textContent = updatedDate.toLocaleDateString('en-US', {
            month: 'short',
            day: 'numeric',
            year: 'numeric',
        });

    // Handle picture
    const pictureContainer = document.getElementById('dashboardModalInvestigationPicture');
    if (pictureContainer) {
        if (investigation.picture_url) {
            pictureContainer.innerHTML = `<img src="${escapeAttr(investigation.picture_url)}" alt="" data-image-view="" data-image-title="${escapeAttr(investigation.name)}" data-image-note="Investigation picture" class="w-full h-full object-cover">`;
        } else {
            pictureContainer.innerHTML = `<i class="fas fa-folder-open w-8 text-purple-400 text-[28px] text-center" aria-hidden="true"></i>`;
        }
    }

    // "Record here" button: lookups are saved to the investigation that is recording
    const setActiveBtn = document.getElementById('dashboardModalSetActiveBtn');
    if (setActiveBtn) {
        const isCurrent =
            currentActiveInvestigationId && investigation.investigation_id === currentActiveInvestigationId;
        if (isCurrent) {
            setActiveBtn.innerHTML =
                '<i class="fas fa-check w-5 text-[17px] text-center" aria-hidden="true"></i> Recording here';
            setActiveBtn.className =
                'flex items-center justify-center gap-2 bg-emerald-950 border border-emerald-600 text-emerald-300 px-4 py-3 rounded-lg cursor-default font-medium';
            setActiveBtn.disabled = true;
        } else {
            setActiveBtn.innerHTML =
                '<i class="fas fa-tower-broadcast w-5 text-[17px] text-center" aria-hidden="true"></i> Record here';
            setActiveBtn.className =
                'flex items-center justify-center gap-2 bg-emerald-600 hover:bg-emerald-500 text-white px-4 py-3 rounded-lg transition-colors font-medium';
            setActiveBtn.disabled = false;
        }
    }

    // Open modal
    const modal = document.getElementById('dashboardInvestigationDetailsModal');
    if (modal) {
        modal.classList.remove('hidden');
        modal.classList.add('flex');
    }
}

function closeDashboardInvestigationDetailsModal() {
    const modal = document.getElementById('dashboardInvestigationDetailsModal');
    if (modal) {
        modal.classList.add('hidden');
        modal.classList.remove('flex');
    }
}

async function setActiveInvestigationDirectly(investigationId) {
    const inv = dashboardInvestigations.find((i) => i.investigation_id === investigationId);
    // Shared selector in main.js keeps the header, localStorage and server in sync
    const ok = await window.selectInvestigation(investigationId, inv ? inv.name : '');
    if (!ok) return;
    currentActiveInvestigationId = investigationId;
    await loadDashboardInvestigations();
}

async function setDashboardInvestigationAsActive() {
    if (!dashboardSelectedInvestigationId) return;
    await setActiveInvestigationDirectly(dashboardSelectedInvestigationId);
    openDashboardInvestigationDetails(dashboardSelectedInvestigationId);
}

function viewDashboardInvestigationResults() {
    if (dashboardSelectedInvestigationId) {
        window.location.href = `/api/investigations/${dashboardSelectedInvestigationId}/view`;
    }
}

function openEditDashboardInvestigationModal() {
    if (!dashboardSelectedInvestigationId) return;
    const inv = dashboardInvestigations.find((i) => i.investigation_id === dashboardSelectedInvestigationId);
    if (!inv) return;

    document.getElementById('editInvName').value = inv.name || '';
    document.getElementById('editInvDescription').value = inv.description || '';
    document.getElementById('editInvStatus').value = inv.status || 'active';

    const editModal = document.getElementById('dashboardEditInvestigationModal');
    if (editModal) {
        editModal.classList.remove('hidden');
        editModal.classList.add('flex');
    }
}

function closeEditDashboardInvestigationModal() {
    const editModal = document.getElementById('dashboardEditInvestigationModal');
    if (editModal) {
        editModal.classList.add('hidden');
        editModal.classList.remove('flex');
    }
}

async function submitEditInvestigation(e) {
    e.preventDefault();
    if (!dashboardSelectedInvestigationId) return;

    const name = document.getElementById('editInvName').value.trim();
    const description = document.getElementById('editInvDescription').value.trim();
    const status = document.getElementById('editInvStatus').value;

    try {
        const response = await fetch(`/api/investigations/${dashboardSelectedInvestigationId}`, {
            method: 'PUT',
            headers: {
                'Content-Type': 'application/json',
            },
            body: JSON.stringify({
                name,
                description,
                status,
            }),
        });

        const data = await response.json();
        if (response.ok && data.status === 'success') {
            showDashboardNotification('Investigation updated successfully!', 'success');
            closeEditDashboardInvestigationModal();
            // asked once the edit window is gone, before the details window opens again
            await window.offerToStopRecording(dashboardSelectedInvestigationId, status, name);
            await loadDashboardInvestigations();
            openDashboardInvestigationDetails(dashboardSelectedInvestigationId);

            if (window.loadInvestigationsDropdown) {
                window.loadInvestigationsDropdown();
            }
        } else {
            throw new Error(data.detail || 'Failed to update investigation');
        }
    } catch (error) {
        console.error('Error updating investigation:', error);
        showDashboardNotification('Failed to update investigation', 'error');
    }
}

async function deleteDashboardInvestigation() {
    if (!dashboardSelectedInvestigationId) return;

    const inv = dashboardInvestigations.find((i) => i.investigation_id === dashboardSelectedInvestigationId);
    const sure = await appConfirm(
        'It goes to the trash with its results and notes, and can be restored below for 30 days.',
        {
            title: `Delete ${inv ? `"${inv.name}"` : 'this investigation'}?`,
            confirmLabel: 'Delete investigation',
            danger: true,
        }
    );
    if (!sure) return;

    try {
        const response = await fetch(`/api/investigations/${dashboardSelectedInvestigationId}`, {
            method: 'DELETE',
        });

        if (response.ok) {
            showDashboardNotification('Moved to the trash', 'success');
            if (currentActiveInvestigationId === dashboardSelectedInvestigationId) {
                currentActiveInvestigationId = null;
            }
            closeDashboardInvestigationDetailsModal();
            await loadDashboardInvestigations();

            if (window.loadInvestigationsDropdown) {
                window.loadInvestigationsDropdown();
            }
        } else {
            throw new Error('Failed to delete investigation');
        }
    } catch (error) {
        console.error('Error deleting investigation:', error);
        showDashboardNotification('Failed to delete investigation', 'error');
    }
}

function openCreateInvestigationModal() {
    if (window.openCreateModal) {
        window.openCreateModal();
    } else {
        const modal = document.getElementById('createInvestigationModal');
        if (modal) {
            modal.classList.remove('hidden');
            modal.classList.add('flex');
        }
    }
}

// The shared notification (main.js), under the name this page's calls use
function showDashboardNotification(message, type = 'success') {
    showTemporaryNotification(message, type);
}

// Keep the grid in sync with changes made through the header selector / create modal
document.addEventListener('investigation:created', loadDashboardInvestigations);
document.addEventListener('investigation:changed', (e) => {
    currentActiveInvestigationId = e.detail ? e.detail.investigationId : null;
    loadDashboardInvestigations();
});

registerActions({
    openDashboardInvestigationDetails,
    closeDashboardInvestigationDetailsModal,
    setActiveInvestigationDirectly,
    setDashboardInvestigationAsActive,
    viewDashboardInvestigationResults,
    openEditDashboardInvestigationModal,
    closeEditDashboardInvestigationModal,
    submitEditInvestigation,
    deleteDashboardInvestigation,
    restoreDashboardInvestigation,
    purgeFromTrash,
    pickInvestigationImport,
});
