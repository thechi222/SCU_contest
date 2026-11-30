from datetime import timedelta

from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from core import services
from core.authentication import hash_token, new_pairing_code
from core.exceptions import ApiError
from core.models import Node, PairingCode
from core.permissions import IsPlatformAdmin
from core.serializers import NodeSerializer, NodeUpdateSerializer

PAIRING_CODE_MINUTES = 10


class PairingCodeView(APIView):
    """產生一次性配對碼,只顯示一次,10 分鐘內有效。設備由校方管理,限管理員產生。"""

    permission_classes = [IsPlatformAdmin]

    def post(self, request):
        code = new_pairing_code()
        expires_at = timezone.now() + timedelta(minutes=PAIRING_CODE_MINUTES)
        PairingCode.objects.create(
            code_hash=hash_token(code), owner=request.user, expires_at=expires_at,
        )
        return Response({"code": code, "expires_at": expires_at})


class NodeDetailView(APIView):
    """管理員調整校內設備:名稱、分享開關、接受租借、每日開放時段、解除隔離,或撤銷設備。

    設備一律由校方管理,任何管理員都可調整,不限於當初配對的帳號。
    """

    permission_classes = [IsPlatformAdmin]

    def patch(self, request, node_id):
        node = Node.objects.filter(pk=node_id).first()
        if node is None:
            raise ApiError("找不到這台設備", code="NOT_FOUND", status_code=404)

        data = NodeUpdateSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        released = "quarantined" in data.validated_data and node.quarantined
        for field, value in data.validated_data.items():
            setattr(node, field, value)
        fields = list(data.validated_data)
        if released:
            node.quarantine_reason = ""
            fields.append("quarantine_reason")
        # 只寫回本次調整的欄位,避免覆蓋排程器同時寫入的隔離狀態
        if fields:
            node.save(update_fields=fields)

        if data.validated_data.get("revoked"):
            services.record("node", f"{node.name} 已撤銷", user=request.user, node=node)
        elif released:
            services.record("node", f"{node.name} 經管理者 {request.user.student_id} 核對後解除隔離",
                            user=request.user, node=node)
        elif "sharing" in data.validated_data:
            state = "開啟" if node.sharing else "關閉"
            services.record("node", f"{node.name} 分享{state}", user=request.user, node=node)
        elif "allow_rental" in data.validated_data:
            state = "開啟" if node.allow_rental else "關閉"
            services.record("node", f"{node.name} 接受租借{state}", user=request.user, node=node)
        elif {"schedule_start", "schedule_end"} & set(data.validated_data):
            window = (f"{node.schedule_start}–{node.schedule_end}"
                      if node.schedule_start and node.schedule_end else "不限時段")
            services.record("node", f"{node.name} 開放時段改為 {window}", user=request.user, node=node)
        return Response(NodeSerializer(node, context={"request": request}).data)
