"""Agent registry Tools (G-15) — 暴露 AgentRegistry 给 Skill/LLM 调用。

参考 tools/skills_tool.py:1568 的注册模式，模块级 registry.register() 会被
discover_builtin_tools() 自动发现（tools/registry.py:119）。
"""

from __future__ import annotations

import json
import logging

from tools.registry import registry, tool_error, tool_result

logger = logging.getLogger(__name__)


def _check_requirements() -> bool:
    """检查 agent 表是否已迁移、storage 是否可用。"""
    try:
        from agent.storage import get_storage_manager
        sm = get_storage_manager()
        return sm.db.is_connected
    except Exception as e:
        logger.debug("agents_tool requirements check failed: %s", e)
        return False


# ── JSON Schemas（OpenAI tool 格式：name/description/parameters 包装。
# 不要注册裸 JSON Schema —— MCP 侧 inputSchema 取 schema["parameters"]，
# 裸形状会让模型看到空参数定义，进而漏传必填参数）──────────────────────

AGENTS_CREATE_SCHEMA = {
    "name": "agents_create",
    "description": "Create a general-purpose agent in the intellect registry.",
    "parameters": {
        "type": "object",
        "properties": {
            "agent_id": {"type": "string", "description": "全局唯一ID，如 us_president_trump / mass_east_0042"},
            "name": {"type": "string", "description": "显示名"},
            "agent_type": {
                "type": "string",
                "enum": ["individual", "admin_organ", "political_party", "news_media", "mass"],
                "description": "类型 code",
            },
            "bio": {"type": "string", "description": "简介（可选）"},
            "avatar": {"type": "string", "description": "头像 URL（可选）"},
            "attributes": {"type": "object", "description": "通用扩展属性（occupation/region 等）"},
            "parent_agent_id": {"type": "string", "description": "简化1对1归属（可选）"},
        },
        "required": ["agent_id", "name", "agent_type"],
    },
}

AGENTS_GET_SCHEMA = {
    "name": "agents_get",
    "description": "Get a single agent by agent_id.",
    "parameters": {
        "type": "object",
        "properties": {
            "agent_id": {"type": "string", "description": "全局唯一ID"},
        },
        "required": ["agent_id"],
    },
}

AGENTS_LIST_SCHEMA = {
    "name": "agents_list",
    "description": "List agents with optional filters (type/status/parent).",
    "parameters": {
        "type": "object",
        "properties": {
            "agent_type": {"type": "string", "description": "按类型过滤"},
            "status": {"type": "string", "enum": ["active", "inactive", "archived"]},
            "parent_agent_id": {"type": "string"},
            "limit": {"type": "integer", "default": 100, "minimum": 1, "maximum": 1000},
            "offset": {"type": "integer", "default": 0, "minimum": 0},
        },
        "required": [],
    },
}

AGENTS_UPDATE_SCHEMA = {
    "name": "agents_update",
    "description": "Update agent fields (only non-null fields are updated).",
    "parameters": {
        "type": "object",
        "properties": {
            "agent_id": {"type": "string"},
            "name": {"type": "string"},
            "bio": {"type": "string", "description": "传空字符串 '' 清空为 NULL"},
            "avatar": {"type": "string", "description": "传空字符串 '' 清空为 NULL"},
            "attributes": {"type": "object"},
            "parent_agent_id": {"type": "string", "description": "传空字符串 '' 清空为 NULL"},
            "status": {"type": "string", "enum": ["active", "inactive", "archived"]},
        },
        "required": ["agent_id"],
    },
}

AGENTS_DELETE_SCHEMA = {
    "name": "agents_delete",
    "description": "Delete an agent (soft-delete by default, hard=true to remove).",
    "parameters": {
        "type": "object",
        "properties": {
            "agent_id": {"type": "string"},
            "hard": {"type": "boolean", "default": False, "description": "true=硬删除, false=软删除"},
        },
        "required": ["agent_id"],
    },
}

AGENTS_CREATE_RELATION_SCHEMA = {
    "name": "agents_create_relation",
    "description": "Create an organizational relation between two agents.",
    "parameters": {
        "type": "object",
        "properties": {
            "source_agent_id": {"type": "string"},
            "target_agent_id": {"type": "string"},
            "relation_type": {
                "type": "string",
                "enum": ["employed_by", "spokesperson_of", "member_of", "subsidiary_of", "belongs_to"],
            },
            "valid_from": {"type": "string", "description": "YYYY-MM-DD"},
            "valid_to": {"type": "string", "description": "YYYY-MM-DD"},
            "attributes": {"type": "object", "description": "如 {title:'资深记者'}"},
        },
        "required": ["source_agent_id", "target_agent_id", "relation_type"],
    },
}

AGENTS_GET_RELATIONS_SCHEMA = {
    "name": "agents_get_relations",
    "description": "Query relations of an agent (outgoing/incoming/both).",
    "parameters": {
        "type": "object",
        "properties": {
            "agent_id": {"type": "string"},
            "direction": {"type": "string", "enum": ["outgoing", "incoming", "both"], "default": "both"},
            "relation_type": {"type": "string"},
        },
        "required": ["agent_id"],
    },
}

AGENTS_GET_RELATION_SCHEMA = {
    "name": "agents_get_relation",
    "description": "Get a single relation by relation_id.",
    "parameters": {
        "type": "object",
        "properties": {
            "relation_id": {"type": "integer"},
        },
        "required": ["relation_id"],
    },
}

AGENTS_UPDATE_RELATION_SCHEMA = {
    "name": "agents_update_relation",
    "description": "Update a relation's valid_from/valid_to/attributes.",
    "parameters": {
        "type": "object",
        "properties": {
            "relation_id": {"type": "integer"},
            "valid_from": {"type": "string", "description": "YYYY-MM-DD; empty string clears to NULL"},
            "valid_to": {"type": "string", "description": "YYYY-MM-DD; empty string clears to NULL"},
            "attributes": {"type": "object"},
        },
        "required": ["relation_id"],
    },
}

AGENTS_DELETE_RELATION_SCHEMA = {
    "name": "agents_delete_relation",
    "description": "Delete a relation by relation_id.",
    "parameters": {
        "type": "object",
        "properties": {
            "relation_id": {"type": "integer"},
        },
        "required": ["relation_id"],
    },
}

AGENTS_LIST_TYPES_SCHEMA = {
    "name": "agents_list_types",
    "description": "List agent type dictionary (5 built-in types, extensible).",
    "parameters": {
        "type": "object",
        "properties": {
            "parent_type_code": {"type": "string"},
            "active_only": {"type": "boolean", "default": True},
        },
        "required": [],
    },
}


# ── Handlers ─────────────────────────────────────────────────────────

def _get_registry():
    from agent.agents import AgentRegistry
    return AgentRegistry()


def _agents_create(args: dict, **kw) -> str:
    try:
        reg = _get_registry()
        result = reg.create_agent(
            agent_id=args["agent_id"],
            name=args["name"],
            agent_type=args["agent_type"],
            bio=args.get("bio"),
            avatar=args.get("avatar"),
            attributes=args.get("attributes"),
            parent_agent_id=args.get("parent_agent_id"),
        )
        return tool_result(result)
    except Exception as e:
        return tool_error(str(e))


def _agents_get(args: dict, **kw) -> str:
    try:
        reg = _get_registry()
        result = reg.get_agent(args["agent_id"])
        if result is None:
            return tool_error(f"agent {args['agent_id']} not found")
        return tool_result(result)
    except Exception as e:
        return tool_error(str(e))


def _agents_list(args: dict, **kw) -> str:
    try:
        reg = _get_registry()
        result = reg.list_agents(
            agent_type=args.get("agent_type"),
            status=args.get("status"),
            parent_agent_id=args.get("parent_agent_id"),
            limit=args.get("limit", 100),
            offset=args.get("offset", 0),
        )
        return tool_result(result)
    except Exception as e:
        return tool_error(str(e))


def _agents_update(args: dict, **kw) -> str:
    try:
        reg = _get_registry()
        result = reg.update_agent(
            agent_id=args["agent_id"],
            name=args.get("name"),
            bio=args.get("bio"),
            avatar=args.get("avatar"),
            attributes=args.get("attributes"),
            parent_agent_id=args.get("parent_agent_id"),
            status=args.get("status"),
        )
        if result is None:
            return tool_error(f"agent {args['agent_id']} not found")
        return tool_result(result)
    except Exception as e:
        return tool_error(str(e))


def _agents_delete(args: dict, **kw) -> str:
    try:
        reg = _get_registry()
        result = reg.delete_agent(args["agent_id"], hard=args.get("hard", False))
        return tool_result(result)
    except Exception as e:
        return tool_error(str(e))


def _agents_create_relation(args: dict, **kw) -> str:
    try:
        reg = _get_registry()
        result = reg.create_relation(
            source_agent_id=args["source_agent_id"],
            target_agent_id=args["target_agent_id"],
            relation_type=args["relation_type"],
            valid_from=args.get("valid_from"),
            valid_to=args.get("valid_to"),
            attributes=args.get("attributes"),
        )
        return tool_result(result)
    except Exception as e:
        return tool_error(str(e))


def _agents_get_relations(args: dict, **kw) -> str:
    try:
        reg = _get_registry()
        result = reg.get_relations(
            agent_id=args["agent_id"],
            direction=args.get("direction", "both"),
            relation_type=args.get("relation_type"),
        )
        return tool_result(result)
    except Exception as e:
        return tool_error(str(e))


def _agents_get_relation(args: dict, **kw) -> str:
    try:
        reg = _get_registry()
        result = reg.get_relation(args["relation_id"])
        return tool_result(result)
    except Exception as e:
        return tool_error(str(e))


def _agents_update_relation(args: dict, **kw) -> str:
    try:
        reg = _get_registry()
        result = reg.update_relation(
            relation_id=args["relation_id"],
            valid_from=args.get("valid_from"),
            valid_to=args.get("valid_to"),
            attributes=args.get("attributes"),
        )
        return tool_result(result)
    except Exception as e:
        return tool_error(str(e))


def _agents_delete_relation(args: dict, **kw) -> str:
    try:
        reg = _get_registry()
        result = reg.delete_relation(args["relation_id"])
        return tool_result(result)
    except Exception as e:
        return tool_error(str(e))


def _agents_list_types(args: dict, **kw) -> str:
    try:
        reg = _get_registry()
        result = reg.list_types(
            parent_type_code=args.get("parent_type_code"),
            active_only=args.get("active_only", True),
        )
        return tool_result(result)
    except Exception as e:
        return tool_error(str(e))


# ── 注册（被 discover_builtin_tools() 自动发现）─────────────────────

registry.register(
    name="agents_create",
    toolset="agents",
    schema=AGENTS_CREATE_SCHEMA,
    handler=_agents_create,
    check_fn=_check_requirements,
    description="Create a general-purpose agent in the intellect registry.",
    emoji="🤖",
)

registry.register(
    name="agents_get",
    toolset="agents",
    schema=AGENTS_GET_SCHEMA,
    handler=_agents_get,
    check_fn=_check_requirements,
    description="Get a single agent by agent_id.",
    emoji="🤖",
)

registry.register(
    name="agents_list",
    toolset="agents",
    schema=AGENTS_LIST_SCHEMA,
    handler=_agents_list,
    check_fn=_check_requirements,
    description="List agents with optional filters (type/status/parent).",
    emoji="🤖",
)

registry.register(
    name="agents_update",
    toolset="agents",
    schema=AGENTS_UPDATE_SCHEMA,
    handler=_agents_update,
    check_fn=_check_requirements,
    description="Update agent fields (only non-null fields are updated).",
    emoji="🤖",
)

registry.register(
    name="agents_delete",
    toolset="agents",
    schema=AGENTS_DELETE_SCHEMA,
    handler=_agents_delete,
    check_fn=_check_requirements,
    description="Delete an agent (soft-delete by default, hard=true to remove).",
    emoji="🤖",
)

registry.register(
    name="agents_create_relation",
    toolset="agents",
    schema=AGENTS_CREATE_RELATION_SCHEMA,
    handler=_agents_create_relation,
    check_fn=_check_requirements,
    description="Create an organizational relation between two agents.",
    emoji="🔗",
)

registry.register(
    name="agents_get_relations",
    toolset="agents",
    schema=AGENTS_GET_RELATIONS_SCHEMA,
    handler=_agents_get_relations,
    check_fn=_check_requirements,
    description="Query relations of an agent (outgoing/incoming/both).",
    emoji="🔗",
)

registry.register(
    name="agents_list_types",
    toolset="agents",
    schema=AGENTS_LIST_TYPES_SCHEMA,
    handler=_agents_list_types,
    check_fn=_check_requirements,
    description="List agent type dictionary (5 built-in types, extensible).",
    emoji="🏷️",
)

registry.register(
    name="agents_get_relation",
    toolset="agents",
    schema=AGENTS_GET_RELATION_SCHEMA,
    handler=_agents_get_relation,
    check_fn=_check_requirements,
    description="Get a single relation by relation_id.",
    emoji="\U0001f517",
)

registry.register(
    name="agents_update_relation",
    toolset="agents",
    schema=AGENTS_UPDATE_RELATION_SCHEMA,
    handler=_agents_update_relation,
    check_fn=_check_requirements,
    description="Update a relation's valid_from/valid_to/attributes.",
    emoji="\U0001f517",
)

registry.register(
    name="agents_delete_relation",
    toolset="agents",
    schema=AGENTS_DELETE_RELATION_SCHEMA,
    handler=_agents_delete_relation,
    check_fn=_check_requirements,
    description="Delete a relation by relation_id.",
    emoji="\U0001f517",
)
