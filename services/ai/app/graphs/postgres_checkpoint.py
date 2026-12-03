"""LangGraph checkpoint storage using the existing tenant-scoped checkpoints table."""

from __future__ import annotations

import base64
from collections.abc import AsyncIterator, Sequence
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    get_checkpoint_id,
    get_checkpoint_metadata,
)
from langgraph.checkpoint.serde.base import SerializerProtocol
from psycopg.types.json import Jsonb

from app.storage.postgres_repo import PostgresRepository


class PostgresCheckpointSaver(BaseCheckpointSaver[str]):
    """Persist full graph snapshots under the existing tenant/user RLS policy."""

    def __init__(
        self,
        repo: PostgresRepository,
        *,
        serde: SerializerProtocol | None = None,
    ) -> None:
        super().__init__(serde=serde)
        self._repo = repo

    @staticmethod
    def _scope(config: RunnableConfig) -> tuple[str, str, str, str]:
        configurable = config.get("configurable", {})
        tenant_id = configurable.get("tenant_id")
        user_id = configurable.get("user_id")
        thread_id = configurable.get("thread_id")
        checkpoint_ns = configurable.get("checkpoint_ns", "") or "default"
        if not tenant_id or not user_id or not thread_id:
            raise ValueError("checkpoint requires authenticated tenant, user, and thread scope")
        return tenant_id, user_id, thread_id, checkpoint_ns

    def _pack(self, value: Any) -> dict[str, str]:
        type_tag, payload = self.serde.dumps_typed(value)
        return {"type": type_tag, "data": base64.b64encode(payload).decode("ascii")}

    def _unpack(self, value: dict[str, str]) -> Any:
        return self.serde.loads_typed(
            (value["type"], base64.b64decode(value["data"], validate=True))
        )

    def _tuple(
        self,
        *,
        tenant_id: str,
        user_id: str,
        thread_id: str,
        checkpoint_ns: str,
        checkpoint_id: str,
        parent_checkpoint_id: str | None,
        state_payload: dict[str, Any],
        metadata: dict[str, str],
    ) -> CheckpointTuple:
        configurable = {
            "thread_id": thread_id,
            "checkpoint_ns": checkpoint_ns,
            "checkpoint_id": checkpoint_id,
            "tenant_id": tenant_id,
            "user_id": user_id,
        }
        return CheckpointTuple(
            config={"configurable": configurable},
            checkpoint=self._unpack(state_payload["checkpoint"]),
            metadata=self._unpack(metadata),
            pending_writes=[
                (row["task_id"], row["channel"], self._unpack(row["value"]))
                for row in state_payload.get("pending_writes", [])
            ],
            parent_config=(
                {
                    "configurable": {
                        **configurable,
                        "checkpoint_id": parent_checkpoint_id,
                    }
                }
                if parent_checkpoint_id
                else None
            ),
        )

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        tenant_id, user_id, thread_id, checkpoint_ns = self._scope(config)
        checkpoint_id = get_checkpoint_id(config)
        async with self._repo._scoped_cursor(tenant_id, user_id) as cur:
            if checkpoint_id:
                await cur.execute(
                    "SELECT checkpoint_id, parent_checkpoint_id, state_payload, metadata "
                    "FROM public.checkpoints WHERE thread_id = %s AND checkpoint_ns = %s "
                    "AND checkpoint_id = %s",
                    (thread_id, checkpoint_ns, checkpoint_id),
                )
            else:
                await cur.execute(
                    "SELECT checkpoint_id, parent_checkpoint_id, state_payload, metadata "
                    "FROM public.checkpoints WHERE thread_id = %s AND checkpoint_ns = %s "
                    "ORDER BY created_at DESC, checkpoint_id DESC LIMIT 1",
                    (thread_id, checkpoint_ns),
                )
            row = await cur.fetchone()
        if row is None:
            return None
        return self._tuple(
            tenant_id=tenant_id,
            user_id=user_id,
            thread_id=thread_id,
            checkpoint_ns=checkpoint_ns,
            checkpoint_id=row["checkpoint_id"],
            parent_checkpoint_id=row["parent_checkpoint_id"],
            state_payload=row["state_payload"],
            metadata=row["metadata"],
        )

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        if config is None:
            raise ValueError("listing checkpoints requires authenticated tenant/user scope")
        tenant_id, user_id, thread_id, checkpoint_ns = self._scope(config)
        before_id = get_checkpoint_id(before) if before else None
        async with self._repo._scoped_cursor(tenant_id, user_id) as cur:
            await cur.execute(
                "SELECT checkpoint_id, parent_checkpoint_id, state_payload, metadata "
                "FROM public.checkpoints WHERE thread_id = %s AND checkpoint_ns = %s "
                "ORDER BY created_at DESC, checkpoint_id DESC",
                (thread_id, checkpoint_ns),
            )
            rows = await cur.fetchall()
        count = 0
        for row in rows:
            if before_id and row["checkpoint_id"] >= before_id:
                continue
            metadata = self._unpack(row["metadata"])
            if filter and any(metadata.get(key) != value for key, value in filter.items()):
                continue
            if limit is not None and count >= limit:
                break
            count += 1
            yield self._tuple(
                tenant_id=tenant_id,
                user_id=user_id,
                thread_id=thread_id,
                checkpoint_ns=checkpoint_ns,
                checkpoint_id=row["checkpoint_id"],
                parent_checkpoint_id=row["parent_checkpoint_id"],
                state_payload=row["state_payload"],
                metadata=row["metadata"],
            )

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        del new_versions
        tenant_id, user_id, thread_id, checkpoint_ns = self._scope(config)
        checkpoint_id = checkpoint["id"]
        parent_id = get_checkpoint_id(config)
        state_payload = {"checkpoint": self._pack(checkpoint), "pending_writes": []}
        packed_metadata = self._pack(get_checkpoint_metadata(config, metadata))
        async with self._repo._scoped_cursor(tenant_id, user_id) as cur:
            await cur.execute(
                "INSERT INTO public.checkpoints "
                "(tenant_id, user_id, thread_id, checkpoint_ns, checkpoint_id, "
                "parent_checkpoint_id, state_payload, metadata) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (tenant_id, user_id, thread_id, checkpoint_ns, checkpoint_id) "
                "DO UPDATE SET parent_checkpoint_id = EXCLUDED.parent_checkpoint_id, "
                "state_payload = jsonb_set(EXCLUDED.state_payload, '{pending_writes}', "
                "COALESCE(public.checkpoints.state_payload->'pending_writes', '[]'::jsonb)), "
                "metadata = EXCLUDED.metadata, "
                "version = public.checkpoints.version + 1",
                (
                    tenant_id,
                    user_id,
                    thread_id,
                    checkpoint_ns,
                    checkpoint_id,
                    parent_id,
                    Jsonb(state_payload),
                    Jsonb(packed_metadata),
                ),
            )
        configurable = dict(config.get("configurable", {}))
        configurable["checkpoint_ns"] = checkpoint_ns
        configurable["checkpoint_id"] = checkpoint_id
        return {**config, "configurable": configurable}

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        tenant_id, user_id, thread_id, checkpoint_ns = self._scope(config)
        checkpoint_id = get_checkpoint_id(config)
        if not checkpoint_id:
            raise ValueError("checkpoint writes require a checkpoint_id")
        async with self._repo._scoped_cursor(tenant_id, user_id) as cur:
            await cur.execute(
                "SELECT state_payload FROM public.checkpoints "
                "WHERE thread_id = %s AND checkpoint_ns = %s AND checkpoint_id = %s FOR UPDATE",
                (thread_id, checkpoint_ns, checkpoint_id),
            )
            row = await cur.fetchone()
            if row is None:
                await cur.execute(
                    "INSERT INTO public.checkpoints "
                    "(tenant_id, user_id, thread_id, checkpoint_ns, checkpoint_id, "
                    "state_payload, metadata) VALUES (%s, %s, %s, %s, %s, %s, %s) "
                    "ON CONFLICT (tenant_id, user_id, thread_id, checkpoint_ns, checkpoint_id) "
                    "DO NOTHING",
                    (
                        tenant_id,
                        user_id,
                        thread_id,
                        checkpoint_ns,
                        checkpoint_id,
                        Jsonb({"pending_writes": []}),
                        Jsonb({}),
                    ),
                )
                await cur.execute(
                    "SELECT state_payload FROM public.checkpoints "
                    "WHERE thread_id = %s AND checkpoint_ns = %s AND checkpoint_id = %s FOR UPDATE",
                    (thread_id, checkpoint_ns, checkpoint_id),
                )
                row = await cur.fetchone()
                if row is None:
                    raise KeyError("checkpoint write is outside authenticated scope")
            payload = row["state_payload"]
            existing = payload.setdefault("pending_writes", [])
            for index, (channel, value) in enumerate(writes):
                if not any(
                    item["task_id"] == task_id
                    and item["channel"] == channel
                    and item["index"] == index
                    for item in existing
                ):
                    existing.append(
                        {
                            "task_id": task_id,
                            "channel": channel,
                            "index": index,
                            "task_path": task_path,
                            "value": self._pack(value),
                        }
                    )
            await cur.execute(
                "UPDATE public.checkpoints SET state_payload = %s, version = version + 1 "
                "WHERE thread_id = %s AND checkpoint_ns = %s AND checkpoint_id = %s",
                (Jsonb(payload), thread_id, checkpoint_ns, checkpoint_id),
            )

    async def adelete_thread(self, thread_id: str) -> None:
        del thread_id
        raise NotImplementedError("thread deletion requires tenant/user scope")
