"""
团队管理服务层 (Team Service)

对应 Java 项目中的 TeamServiceImpl，负责团队 CRUD、成员管理、
树形结构构建等核心业务逻辑。

所有数据库操作使用 异步会话（AsyncSession），通过 db_manager.get_session("user")
获取数据库连接。每个方法独立管理事务边界。
"""
from typing import Optional, List, Dict, Any, Union
from datetime import datetime, timezone

from sqlalchemy import select, func, and_, delete
from loguru import logger

from common.database import db_manager
from common.result import PageResult, ResultCode
from common.serializer import model_to_dict
from apps.user_auth.models import Team, TeamMember, User


class TeamService:
    """
    团队管理服务

    提供团队创建、查询、更新、删除、成员管理等核心方法。
    所有方法均为静态方法，无需实例化。
    """

    # =========================================================================
    # 私有辅助方法
    # =========================================================================

    @staticmethod
    async def _recalc_member_count(session, team_id: int) -> int:
        """
        重新计算团队的成员数量（用于确保 member_count 冗余字段准确）

        查询 TeamMember 表中该团队未被删除的成员数。

        Args:
            session: 数据库会话（AsyncSession）
            team_id: 团队ID

        Returns:
            int: 当前未被删除的成员数量
        """
        logger.debug(f"[团队服务] 重新计算团队 {team_id} 的成员数量")
        count_stmt = (
            select(func.count())
            .select_from(TeamMember)
            .where(TeamMember.team_id == team_id)  # TeamMember 无 deleted 列
        )
        count = (await session.execute(count_stmt)).scalar() or 0
        logger.debug(f"[团队服务] 团队 {team_id} 当前成员数: {count}")
        return count

    @staticmethod
    def _build_team_tree(teams_list: list[dict]) -> list[dict]:
        """
        根据 team_code 的点号分隔构建团队树

        编码中不含点号的为根节点，含点号的按最后一段拆分找出父节点。
        例如编码为 "group1.sub1.leaf" 的团队，其父团队编码为 "group1.sub1"。

        Args:
            teams_list: 所有团队的字典列表，每个字典需含 team_code 字段

        Returns:
            list[dict]: 树形结构的根节点列表，每个节点含 children 子节点列表
        """
        logger.debug(f"[团队服务] 构建团队树，团队总数: {len(teams_list)}")
        roots: list[dict] = []
        children_map: dict[str, list[dict]] = {}

        # 遍历团队，按 team_code 分组
        for t in teams_list:
            code = t.get("teamCode") or ""
            if "." not in code:
                # 无点号 = 根节点
                roots.append(t)
            else:
                # 有点号 = 子节点，找到其父节点编码
                parent_code = code.rsplit(".", 1)[0]
                children_map.setdefault(parent_code, []).append(t)

        # 将子节点挂载到父节点
        for t in teams_list:
            code = t.get("teamCode") or ""
            if code in children_map:
                t["children"] = children_map[code]

        if not children_map:
            logger.debug("[团队服务] 团队成员编码中无层级结构，返回扁平列表")
            return roots

        logger.debug(f"[团队服务] 团队树构建完成，根节点数: {len(roots)}")
        return roots

    # =========================================================================
    # 团队 CRUD 方法
    # =========================================================================

    @staticmethod
    async def create_team(dto, owner_id: int) -> Optional[dict]:
        """
        创建新团队

        创建者自动成为团队的 owner 成员。如果指定了 team_code 且已存在，
        返回 None 表示团队编码冲突。

        Args:
            dto: TeamCreateDTO，包含 team_name、team_code、description 等字段
            owner_id: 创建者（管理员）的用户 ID

        Returns:
            Optional[dict]: 创建成功返回团队信息字典，编码冲突返回 None

        Raises:
            Exception: 数据库操作失败时可能抛出异常
        """
        logger.info(f"[团队服务] 开始创建团队: name='{dto.team_name}', owner_id={owner_id}")
        async with db_manager.get_session("user") as session:
            # 如果指定了 team_code，检查唯一性
            if dto.team_code:
                existing = await session.execute(
                    select(Team).where(
                        and_(Team.team_code == dto.team_code, Team.deleted == 0)
                    )
                )
                if existing.scalar_one_or_none():
                    logger.warning(
                        f"[团队服务] 创建团队失败：团队编码 '{dto.team_code}' 已存在"
                    )
                    return None

            # 创建团队
            team = Team(
                team_name=dto.team_name,
                team_code=dto.team_code,
                description=dto.description,
                leader_id=owner_id,
                member_count=0,
                status=1,  # 默认正常状态
            )
            session.add(team)
            await session.flush()

            # 创建者自动成为团队 owner 成员
            tm = TeamMember(
                team_id=team.id,
                user_id=owner_id,
                member_role="owner",
                join_time=datetime.now(timezone.utc),
            )
            session.add(tm)
            await session.flush()

            # 更新成员计数为 1
            team.member_count = 1
            await session.flush()

            logger.info(
                f"[团队服务] 团队创建成功: '{team.team_name}' (ID={team.id}), "
                f"owner_id={owner_id}"
            )
            return model_to_dict(team)

    @staticmethod
    async def page_teams(
        current: int = 1,
        size: int = 10,
        team_name: Optional[str] = None,
        status: Optional[int] = None,
    ) -> PageResult:
        """
        分页查询团队列表

        支持团队名称模糊搜索和状态筛选。
        返回数据中包含 leader 用户基本信息。

        Args:
            current: 当前页码（从 1 开始）
            size: 每页数量（1-100）
            team_name: 团队名称模糊搜索关键字，可选
            status: 状态筛选（0=禁用，1=正常），可选

        Returns:
            PageResult: 分页结果，包含 total、pages、records 等字段。
                       records 中每条记录含 leader 信息字典。
        """
        logger.info(
            f"[团队服务] 分页查询团队: current={current}, size={size}, "
            f"team_name={team_name}, status={status}"
        )
        async with db_manager.get_session("user") as session:
            # 构建查询条件
            conditions = [Team.deleted == 0]

            if team_name:
                conditions.append(Team.team_name.contains(team_name))
            if status is not None:
                conditions.append(Team.status == status)

            # 统计总数
            total_stmt = select(func.count()).select_from(Team).where(and_(*conditions))
            total = (await session.execute(total_stmt)).scalar() or 0

            # 分页查询
            stmt = (
                select(Team)
                .where(and_(*conditions))
                .offset((current - 1) * size)
                .limit(size)
                .order_by(Team.created_at.desc())
            )
            result = await session.execute(stmt)
            teams = result.scalars().all()

            # 为每个团队补全 leader 信息
            records = []
            for team in teams:
                record = model_to_dict(team)
                # 查询团队负责人信息
                if team.leader_id:
                    owner_result = await session.execute(
                        select(User.username, User.real_name, User.avatar).where(
                            and_(User.id == team.leader_id, User.deleted == 0)
                        )
                    )
                    owner = owner_result.first()
                    if owner:
                        record["leader"] = {
                            "userId": team.leader_id,
                            "username": owner[0],
                            "realName": owner[1],
                            "avatar": owner[2],
                        }
                records.append(record)

            logger.info(
                f"[团队服务] 团队分页查询完成: total={total}, "
                f"当前页记录数={len(records)}"
            )
            return PageResult.of(current, size, total, records)

    @staticmethod
    async def get_team_tree() -> list[dict]:
        """
        获取团队树形结构

        通过 team_code 中的点号（.）判断层级关系。
        查询所有启用且未被删除的团队，构建树形结构返回。

        Returns:
            list[dict]: 树形结构的根节点列表，每个节点含 children 子节点列表

        Raises:
            Exception: 数据库查询失败时可能抛出异常
        """
        logger.info("[团队服务] 开始构建团队树")
        async with db_manager.get_session("user") as session:
            # 查询所有活跃的团队
            result = await session.execute(
                select(Team)
                .where(and_(Team.deleted == 0, Team.status == 1))
                .order_by(Team.team_name.asc())
            )
            teams = result.scalars().all()

            team_dicts = [model_to_dict(team) for team in teams]
            tree = TeamService._build_team_tree(team_dicts)

            logger.info(f"[团队服务] 团队树构建完成: 团队总数={len(teams)}")
            return tree

    @staticmethod
    async def get_team_detail(team_id: int) -> Optional[dict]:
        """
        获取团队详情（含成员列表）

        返回团队的完整信息和所有当前成员的基本资料。

        Args:
            team_id: 团队ID

        Returns:
            Optional[dict]: 团队详情字典（含 members 字段），团队不存在返回 None

        Raises:
            Exception: 数据库操作失败时可能抛出异常
        """
        logger.info(f"[团队服务] 查询团队详情: team_id={team_id}")
        async with db_manager.get_session("user") as session:
            # 查询团队
            result = await session.execute(
                select(Team).where(and_(Team.id == team_id, Team.deleted == 0))
            )
            team = result.scalar_one_or_none()
            if team is None:
                logger.warning(f"[团队服务] 查询团队详情失败：ID={team_id} 不存在")
                return None

            team_dict = model_to_dict(team)

            # 查询团队成员及其用户信息
            member_result = await session.execute(
                select(TeamMember, User.username, User.real_name, User.avatar)
                .join(User, User.id == TeamMember.user_id, isouter=False)
                .where(
                    and_(
                        TeamMember.team_id == team_id,
                        # TeamMember 无 deleted 列,
                    )
                )
            )
            members = []
            for row in member_result:
                tm, username, real_name, avatar = row
                members.append({
                    "id": tm.id,
                    "teamId": tm.team_id,
                    "userId": tm.user_id,
                    "role": tm.member_role,
                    "username": username,
                    "realName": real_name,
                    "avatar": avatar,
                    "joinedAt": str(tm.join_time) if tm.join_time else None,
                })

            team_dict["members"] = members
            logger.info(
                f"[团队服务] 团队详情查询成功: team_id={team_id}, "
                f"成员数={len(members)}"
            )
            return team_dict

    @staticmethod
    async def update_team(team_id: int, dto) -> Optional[dict]:
        """
        更新团队信息（部分更新）

        仅更新传入的非空字段（exclude_unset=True）。

        Args:
            team_id: 团队ID
            dto: TeamUpdateDTO，包含要更新的字段（team_name、description、
                 status 等）

        Returns:
            Optional[dict]: 更新成功返回团队信息字典，团队不存在返回 None

        Raises:
            Exception: 数据库操作失败时可能抛出异常
        """
        logger.info(f"[团队服务] 更新团队: team_id={team_id}")
        async with db_manager.get_session("user") as session:
            # 查找团队
            result = await session.execute(
                select(Team).where(and_(Team.id == team_id, Team.deleted == 0))
            )
            team = result.scalar_one_or_none()
            if team is None:
                logger.warning(f"[团队服务] 更新团队失败：ID={team_id} 不存在")
                return None

            # 动态更新非空字段
            update_data = dto.model_dump(exclude_unset=True)
            for key, value in update_data.items():
                if value is not None:
                    setattr(team, key, value)

            await session.flush()

            logger.info(f"[团队服务] 团队更新成功: team_id={team_id}")
            return model_to_dict(team)

    @staticmethod
    async def delete_team(team_id: int) -> bool:
        """
        软删除团队

        同时清理团队成员记录。将 deleted 标记设为 1，不物理删除记录。

        Args:
            team_id: 要删除的团队ID

        Returns:
            bool: 删除成功返回 True，团队不存在返回 False

        Raises:
            Exception: 数据库操作失败时可能抛出异常
        """
        logger.info(f"[团队服务] 软删除团队: team_id={team_id}")
        async with db_manager.get_session("user") as session:
            # 查找团队
            result = await session.execute(
                select(Team).where(and_(Team.id == team_id, Team.deleted == 0))
            )
            team = result.scalar_one_or_none()
            if team is None:
                logger.warning(f"[团队服务] 删除团队失败：ID={team_id} 不存在")
                return False

            # 软删除所有团队成员记录
            await session.execute(
                delete(TeamMember).where(TeamMember.team_id == team_id)
            )

            # 软删除团队
            team.deleted = 1
            team.member_count = 0  # 归零成员数
            await session.flush()

            logger.info(f"[团队服务] 团队软删除成功: team_id={team_id}")
            return True

    # =========================================================================
    # 团队成员管理方法
    # =========================================================================

    @staticmethod
    async def add_members(
        team_id: int, user_ids: list[int]
    ) -> Optional[dict]:
        """
        添加团队成员

        可以一次添加多个用户。已存在的成员会被跳过（不报错）。
        会验证用户是否存在。

        Args:
            team_id: 团队ID
            user_ids: 要添加的用户ID列表

        Returns:
            Optional[dict]: 成功返回 {"added": int, "skipped": int, "total": int}
                           字典，团队不存在返回 None

        Raises:
            Exception: 数据库操作失败时可能抛出异常
        """
        logger.info(
            f"[团队服务] 添加团队成员: team_id={team_id}, "
            f"user_ids={user_ids}"
        )
        async with db_manager.get_session("user") as session:
            # 验证团队存在
            team_result = await session.execute(
                select(Team).where(and_(Team.id == team_id, Team.deleted == 0))
            )
            team = team_result.scalar_one_or_none()
            if team is None:
                logger.warning(f"[团队服务] 添加成员失败：团队 ID={team_id} 不存在")
                return None

            # 重新计算当前成员数（确保计数准确）
            current_count = await TeamService._recalc_member_count(session, team_id)

            # 获取当前已有的成员ID集合（用于去重）
            existing_result = await session.execute(
                select(TeamMember.user_id).where(
                    TeamMember.team_id == team_id  # TeamMember 无 deleted 列
                )
            )
            existing_ids = set(row[0] for row in existing_result)

            added = 0
            skipped = 0
            for uid in user_ids:
                # 跳过已存在的成员
                if uid in existing_ids:
                    skipped += 1
                    continue

                # 验证用户存在
                user_result = await session.execute(
                    select(User).where(and_(User.id == uid, User.deleted == 0))
                )
                if user_result.scalar_one_or_none() is None:
                    logger.warning(f"[团队服务] 添加成员跳过：用户 ID={uid} 不存在")
                    continue

                # 添加成员
                tm = TeamMember(
                    team_id=team_id,
                    user_id=uid,
                    member_role="member",
                    join_time=datetime.now(timezone.utc),
                )
                session.add(tm)
                existing_ids.add(uid)
                added += 1

            # 更新成员计数
            team.member_count = current_count + added
            await session.flush()

            logger.info(
                f"[团队服务] 向团队 {team_id} 添加了 {added} 名成员，"
                f"跳过 {skipped} 名已存在成员"
            )
            return {"added": added, "skipped": skipped, "total": team.member_count}

    @staticmethod
    async def get_members(team_id: int) -> Optional[list[dict]]:
        """
        获取团队所有成员列表

        返回成员在团队中的角色和用户基本资料。
        按角色优先级（owner > admin > member）和加入时间排序。

        Args:
            team_id: 团队ID

        Returns:
            Optional[list[dict]]: 成员列表（含 username、real_name、avatar、
                                  email、role 等信息），团队不存在返回 None

        Raises:
            Exception: 数据库操作失败时可能抛出异常
        """
        logger.info(f"[团队服务] 查询团队成员: team_id={team_id}")
        async with db_manager.get_session("user") as session:
            # 验证团队存在
            team_result = await session.execute(
                select(Team).where(and_(Team.id == team_id, Team.deleted == 0))
            )
            team = team_result.scalar_one_or_none()
            if team is None:
                logger.warning(f"[团队服务] 查询团队成员失败：团队 ID={team_id} 不存在")
                return None

            # 查询成员（联表查用户信息）
            member_result = await session.execute(
                select(
                    TeamMember, User.username, User.real_name, User.avatar, User.email
                )
                .join(User, User.id == TeamMember.user_id, isouter=False)
                .where(
                    and_(
                        TeamMember.team_id == team_id,
                        # TeamMember 无 deleted 列,
                    )
                )
                .order_by(
                    # 按角色优先级和加入时间排序
                    TeamMember.member_role.desc(),
                    TeamMember.join_time.asc(),
                )
            )
            members = []
            for row in member_result:
                tm, username, real_name, avatar, email = row
                members.append({
                    "id": tm.id,
                    "teamId": tm.team_id,
                    "userId": tm.user_id,
                    "role": tm.member_role,
                    "username": username,
                    "realName": real_name,
                    "avatar": avatar,
                    "email": email,
                    "joinedAt": str(tm.join_time) if tm.join_time else None,
                })

            logger.info(
                f"[团队服务] 团队成员查询成功: team_id={team_id}, "
                f"成员数={len(members)}"
            )
            return members

    @staticmethod
    async def remove_member(team_id: int, user_id: int) -> Optional[str]:
        """
        移除团队成员

        不能移除团队的负责人 (leader_id)。

        Args:
            team_id: 团队ID
            user_id: 要移除的用户ID

        Returns:
            Optional[str]: 成功返回 None（无错误），
                           失败返回错误消息字符串（团队不存在 / 不能移除负责人 / 成员不在团队中）

        Raises:
            Exception: 数据库操作失败时可能抛出异常
        """
        logger.info(
            f"[团队服务] 移除团队成员: team_id={team_id}, user_id={user_id}"
        )
        async with db_manager.get_session("user") as session:
            # 验证团队存在
            team_result = await session.execute(
                select(Team).where(and_(Team.id == team_id, Team.deleted == 0))
            )
            team = team_result.scalar_one_or_none()
            if team is None:
                logger.warning(f"[团队服务] 移除成员失败：团队 ID={team_id} 不存在")
                return "团队不存在"

            # 不允许移除团队的 leader
            if team.leader_id == user_id:
                logger.warning(
                    f"[团队服务] 移除成员失败：不能移除团队 {team_id} "
                    f"的负责人 (user_id={user_id})"
                )
                return "不能移除团队负责人"

            # 查找并移除成员
            member_result = await session.execute(
                select(TeamMember).where(
                    and_(
                        TeamMember.team_id == team_id,
                        TeamMember.user_id == user_id,
                        # TeamMember 无 deleted 列,
                    )
                )
            )
            member = member_result.scalar_one_or_none()
            if member is None:
                logger.warning(
                    f"[团队服务] 移除成员失败：用户 {user_id} 不在团队 {team_id} 中"
                )
                return "成员不在该团队中"

            # TeamMember 无 deleted 列，物理删除
            await session.delete(member)
            # 更新团队成员计数
            team.member_count = max(0, (team.member_count or 1) - 1)
            await session.flush()

            logger.info(
                f"[团队服务] 从团队 {team_id} 中成功移除了用户 {user_id}"
            )
            return None
