# -*- coding: utf-8 -*-
"""用户管理页守卫（第 51 轮，gap-list #69/#70/#71）。

#69：列表加载失败只依赖拦截器 toast，表格变空且「共 0 个账号」；`/auth/me` 失败被 ignore，
     `currentUserId` 为 null 时行内「不能删除自己 / 不能改自己角色」的禁用判断全部失效。
#70：改角色 / 删除 / 重置密码 / 批量预览与执行没有防重入，连点会弹多个确认框或发两次请求。
#71：重置密码输入不足 6 位仍发请求，等后端 400 才提示；纯空格被当成有效输入。
"""
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "src"


def _src() -> str:
    return (FRONTEND / "views" / "UserManage.vue").read_text(encoding="utf-8")


def test_user_manage_load_errors_visible_and_retryable():
    """A3/B3/F2（gap-list #69）：列表与当前账号加载失败要留页面提示、给重试，并禁用危险操作。"""
    src = _src()
    tpl = src.split("<script setup>")[0]

    assert "const loadError = ref('')" in src and "const meError = ref('')" in src
    assert "function apiErrorText" in src and "ECONNABORTED" in src
    assert "api.get('/auth/users'" in src and "silent: true" in src
    assert "api.get('/auth/me', { silent: true })" in src
    assert "async function reloadAll()" in src and "onMounted(reloadAll)" in src

    users_block = src.split("async function loadUsers()")[1].split("function reload()")[0]
    assert "users.value = []" in users_block and "total.value = 0" in users_block, (
        "加载失败后仍保留旧列表，会被当成当前筛选的结果"
    )
    assert "loadError.value = `用户列表加载失败：${apiErrorText(e)}`" in users_block
    assert "loadError.value = ''" in users_block, "成功加载后未清掉旧错误"

    me_block = src.split("async function loadMe()")[1].split("async function reloadAll()")[0]
    assert "currentUserId.value = null" in me_block and "meReady.value = false" in me_block
    assert "当前账号信息加载失败" in me_block

    assert 'v-if="loadError || meError"' in tpl
    assert '@click="reloadAll">重试加载' in tpl
    assert ':disabled="!meReady || !selection.length"' in tpl
    assert ':disabled="!meReady" @click="openBatch(\'filters\')"' in tpl
    assert "return meReady.value && row.id !== currentUserId.value" in src, (
        "身份未确认时仍允许勾选/操作账号"
    )


def test_user_manage_write_actions_guard_inflight():
    """A1/A2/C1（gap-list #70）：写操作有在途标记，连点不会重复确认或重复提交。"""
    src = _src()
    tpl = src.split("<script setup>")[0]

    assert "const roleBusyId = ref(null)" in src and "const deleteBusyId = ref(null)" in src
    assert ':loading="roleBusyId === row.id"' in tpl
    assert ':loading="deleteBusyId === row.id"' in tpl
    assert "roleBusyId != null || deleteBusyId != null" in tpl

    role = src.split("async function toggleRole(row)")[1].split("function openReset(row)")[0]
    assert "if (roleBusyId.value != null || deleteBusyId.value != null) return" in role
    assert role.count("roleBusyId.value = row.id") == 1
    assert role.count("roleBusyId.value = null") >= 2, "取消按钮与 finally 都要复位在途标记"
    assert "await loadUsers()" in role

    remove = src.split("async function removeUser(row)")[1].split("function canSelect(row)")[0]
    assert "if (deleteBusyId.value != null || roleBusyId.value != null) return" in remove
    assert remove.count("deleteBusyId.value = row.id") == 1
    assert remove.count("deleteBusyId.value = null") >= 2
    assert "await loadUsers()" in remove

    reset = src.split("async function submitReset()")[1].split("async function copyPassword()")[0]
    assert "if (resetDialog.loading) return" in reset

    preview = src.split("async function previewBatch()")[1].split("async function executeBatch()")[0]
    assert "if (batch.loading) return" in preview
    execute = src.split("async function executeBatch()")[1].split("onMounted(")[0]
    assert "if (batch.loading || batch.confirm !== 'DELETE') return" in execute


def test_user_manage_empty_state_explains_and_clears_filters():
    """B2（gap-list #72）：无匹配结果要说清是筛选导致、给出清空筛选入口，失败态不冒充无数据。"""
    src = _src()
    tpl = src.split("<script setup>")[0]

    assert "<template #empty>" in tpl
    empty_block = tpl.split("<template #empty>")[1].split("<!-- 自己和管理员不可勾选")[0]
    assert 'v-if="loadError"' in empty_block and "账号列表未加载成功" in empty_block
    assert 'v-else-if="hasFilters"' in empty_block
    assert "没有符合当前筛选条件的账号" in empty_block
    assert '@click="clearFilters">清空筛选' in empty_block
    assert "还没有账号" in empty_block

    assert "const hasFilters = computed" in src
    assert "filters.q.trim() !== '' || filters.role !== ''" in src
    clear_fn = src.split("function clearFilters()")[1].split("const resetDialog")[0]
    assert "filters.q = ''" in clear_fn and "filters.role = ''" in clear_fn and "reload()" in clear_fn


def test_user_manage_search_inputs_are_length_bounded():
    """C3（gap-list #73）：q 上限 50 字在后端 422，前端必须在入口就限住并 trim。"""
    src = _src()
    tpl = src.split("<script setup>")[0]

    search_input = tpl.split('v-model="filters.q"')[1].split("/>")[0]
    assert 'maxlength="50"' in search_input, "用户搜索框未限 50 字，超长会被后端 422 只显示「请求失败」"
    batch_input = tpl.split('v-model="batch.q"')[1].split("/>")[0]
    assert 'maxlength="50"' in batch_input, "批量条件 q 未限 50 字"
    assert "q: filters.q.trim().slice(0, 50)" in src
    assert "q: (batch.q || '').trim().slice(0, 50)" in src


def test_user_manage_reset_password_validates_before_request():
    """C3（gap-list #71）：密码长度在前端入口拦下，不足 6 位不发请求；空白视为自动生成。"""
    src = _src()
    reset = src.split("async function submitReset()")[1].split("async function copyPassword()")[0]

    assert "const pwd = resetDialog.password.trim()" in reset
    assert "if (pwd && pwd.length < 6)" in reset
    assert "新密码至少 6 位；留空将自动生成临时密码" in reset
    assert reset.index("新密码至少 6 位") < reset.index("api.post("), "长度校验放在请求之后等于没拦"
    assert "password: pwd || null" in reset
    assert "password: resetDialog.password" not in reset


def test_user_manage_batch_condition_change_invalidates_preview():
    """C1/E2/F2（#102）：预览后改筛选条件必须清掉旧预览与已输入的 DELETE，执行前须有当前预览。"""
    src = _src()
    tpl = src.split("<script setup>")[0]

    assert "let batchVersion = 0" in src
    watch_block = src.split(
        "() => [batch.scope, batch.q, batch.role, batch.createdBefore, batch.onlyEmpty]"
    )[1][:400]
    assert "batch.preview = null" in watch_block
    assert "batch.confirm = ''" in watch_block
    assert "batchVersion += 1" in watch_block

    preview = src.split("async function previewBatch()")[1].split("async function executeBatch()")[0]
    assert "const version = batchVersion" in preview
    assert "const payload = batchPayload()" in preview
    assert "if (version !== batchVersion)" in preview
    assert "条件已变化，请重新预览影响" in preview
    assert preview.index("const version = batchVersion") < preview.index("await api.post("), (
        "版本必须在发请求前捕获，否则响应晚到时会覆盖新条件的预览"
    )
    assert preview.index("if (version !== batchVersion)") < preview.index("batch.preview = res"), (
        "过期响应必须先被拦截，不能写回 preview"
    )

    execute = src.split("async function executeBatch()")[1].split("onMounted(")[0]
    assert "if (!batch.preview || !batch.preview.deletable)" in execute, (
        "执行删除没有要求当前预览可删除"
    )
    for field in ('v-model="batch.q"', 'v-model="batch.role"', 'v-model="batch.createdBefore"', 'v-model="batch.onlyEmpty"'):
        fragment = tpl.split(field)[1][:300]
        assert ':disabled="batch.loading"' in fragment.split("/>")[0].split("</el-")[0], (
            f"{field} 预览请求在途仍可修改条件"
        )


def test_user_manage_load_users_discards_stale_responses():
    """C1/C2（gap-list #120）：搜索/角色筛选/分页/刷新并发时，旧用户列表响应不得覆盖当前结果。"""
    src = _src()
    assert "let usersSeq = 0" in src

    users_block = src.split("async function loadUsers()")[1].split("function reload()")[0]
    assert "const seq = ++usersSeq" in users_block
    assert users_block.index("const seq = ++usersSeq") < users_block.index("await api.get('/auth/users'")
    assert users_block.count("if (seq !== usersSeq) return") >= 2, "成功与失败分支都要丢弃过期响应"
    assert users_block.index("if (seq !== usersSeq) return") < users_block.index("users.value = res.items")
    assert users_block.index("if (seq !== usersSeq) return", users_block.index("} catch")) < users_block.index(
        "users.value = []"
    ), "过期失败不得清空新查询的列表"
    assert "if (seq === usersSeq) loading.value = false" in users_block, (
        "旧请求的 finally 会提前结束新请求的加载态"
    )
