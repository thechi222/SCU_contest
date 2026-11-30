from django.conf import settings
from django.utils import timezone
from rest_framework import serializers

from core.models import (
    Artifact, Batch, Event, Job, Node, Rental, User, normalize_student_id,
)
from core.validators import validate_account_id, validate_person_name
from core.profiles import (
    AVAILABLE_KINDS, AVAILABLE_WORKSPACES, CPU_KINDS, PROFILES, TASKS, WORKSPACES, capability_verified,
)

KIND_CHOICES = list(PROFILES)        # 已定義的任務類型
STAGES = ["下載輸入", "載入模型", "GPU 運算中", "CPU 運算中", "上傳結果"]
# 互動式工作階段的建置與啟動進度(README §4.10)
RENTAL_STAGES = ["建置環境", "下載模型", "自我測試", "啟動容器", "可以連線"]


def validate_capabilities(value):
    """只接受通過該機自我測試、且模型版本與平台一致的能力回報。

    GPU 任務須有 CUDA 自我測試(`cuda_verified`)與顯示記憶體量測;CPU 任務(§4.1 `device`)
    改以 CPU 自我測試(`cpu_verified`)為準,不需要顯示記憶體數據。
    """
    if not isinstance(value, dict) or not set(value) <= set(PROFILES):
        raise serializers.ValidationError("未知的任務能力")
    for kind, capability in value.items():
        if kind in CPU_KINDS:
            if not isinstance(capability, dict) or set(capability) - {"profile", "cpu_verified", "peak_vram_mb"}:
                raise serializers.ValidationError("能力格式不正確")
            if capability.get("profile") != PROFILES[kind] or capability.get("cpu_verified") is not True:
                raise serializers.ValidationError("任務必須先通過 CPU 自我測試")
            continue
        if not isinstance(capability, dict) or set(capability) - {"profile", "cuda_verified", "peak_vram_mb"}:
            raise serializers.ValidationError("能力格式不正確")
        if capability.get("profile") != PROFILES[kind] or capability.get("cuda_verified") is not True:
            raise serializers.ValidationError("任務必須先通過 GPU 自我測試")
        peak = capability.get("peak_vram_mb")
        if isinstance(peak, bool) or not isinstance(peak, (int, float)) or not 0 < peak < 1_000_000:
            raise serializers.ValidationError("顯示記憶體測試數據不正確")
    return value


class UserSerializer(serializers.ModelSerializer):
    is_admin = serializers.BooleanField(source="is_staff", read_only=True)

    class Meta:
        model = User
        fields = ["id", "student_id", "email", "name", "role",
                  "max_running", "daily_limit", "is_admin"]


class StudentIdField(serializers.CharField):
    """學號欄位:允許輸入時夾帶空白或連字號,一律正規化後再比對。"""

    def to_internal_value(self, data):
        return normalize_student_id(super().to_internal_value(data))


class LoginSerializer(serializers.Serializer):
    student_id = StudentIdField(max_length=30)
    password = serializers.CharField(write_only=True)


class RegisterSerializer(serializers.Serializer):
    """自行註冊。身分為使用者自行申報,配額仍由管理者調整(README §4.11)。"""

    student_id = StudentIdField(max_length=30)
    name = serializers.CharField(max_length=100)
    role = serializers.ChoiceField(choices=User.Role.choices)
    password = serializers.CharField(write_only=True)
    email = serializers.EmailField(required=False, allow_blank=True, default="")
    invite_code = serializers.CharField(required=False, allow_blank=True, default="", write_only=True)

    def validate_student_id(self, value):
        if User.objects.filter(student_id=value).exists():
            raise serializers.ValidationError("這個學號已經註冊過")
        return value

    def validate_name(self, value):
        value = value.strip()
        if len(value) < 2:
            raise serializers.ValidationError("請填寫完整姓名")
        validate_person_name(value)                                 # 中文或英文皆可
        return value

    def validate(self, attrs):
        # 學生為 8 碼數字,教職員的員工編號放寬為 4–20 碼英數字
        validate_account_id(attrs["student_id"], attrs["role"])
        return attrs

    def validate_email(self, value):
        value = value.strip().lower()
        if value and User.objects.filter(email=value).exists():
            raise serializers.ValidationError("這個信箱已經使用過")
        return value


class PasswordChangeSerializer(serializers.Serializer):
    current_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True)   # 長度與複雜度由密碼檢核決定


class NodeSerializer(serializers.ModelSerializer):
    owner_name = serializers.CharField(source="owner.name", read_only=True)
    kinds = serializers.SerializerMethodField()
    is_mine = serializers.SerializerMethodField()

    class Meta:
        model = Node
        fields = [
            "id", "name", "owner_name", "is_mine", "gpu_name", "memory_mb", "kinds",
            "sharing", "local_enabled", "allow_rental", "revoked", "quarantined", "quarantine_reason",
            "schedule_start", "schedule_end", "utc_offset_minutes", "telemetry", "last_seen",
        ]

    def get_kinds(self, node) -> list[str]:
        return sorted(node.capabilities)

    def get_is_mine(self, node) -> bool:
        request = self.context.get("request")
        return bool(request and node.owner_id == request.user.id)


class NodeUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=60, required=False)
    sharing = serializers.BooleanField(required=False)
    allow_rental = serializers.BooleanField(required=False)
    revoked = serializers.BooleanField(required=False)
    quarantined = serializers.BooleanField(required=False)   # 只接受 false:管理者核對後解除隔離
    schedule_start = serializers.RegexField(r"^(?:[01]\d|2[0-3]):[0-5]\d$", required=False, allow_null=True)
    schedule_end = serializers.RegexField(r"^(?:[01]\d|2[0-3]):[0-5]\d$", required=False, allow_null=True)
    utc_offset_minutes = serializers.IntegerField(min_value=-720, max_value=840, required=False)

    def validate_quarantined(self, value):
        if value:
            raise serializers.ValidationError("隔離由平台在設備失聯時設定;要暫停設備請關閉分享或撤銷")
        return value


class BatchReviewSerializer(serializers.Serializer):
    note = serializers.CharField(max_length=200, required=False, allow_blank=True)


class ArtifactSerializer(serializers.ModelSerializer):
    class Meta:
        model = Artifact
        fields = ["id", "name", "media_type", "size"]


class JobSerializer(serializers.ModelSerializer):
    artifacts = ArtifactSerializer(many=True, read_only=True)

    class Meta:
        model = Job
        fields = [
            "id", "batch_id", "kind", "profile", "filename", "input_bytes", "status",
            "stage", "progress", "attempt_count", "error", "artifacts",
            "created_at", "completed_at",
        ]


class BatchSerializer(serializers.ModelSerializer):
    jobs = JobSerializer(many=True, read_only=True)
    node_id = serializers.UUIDField(read_only=True, allow_null=True)
    node_name = serializers.CharField(source="node.name", read_only=True, default=None)

    class Meta:
        model = Batch
        fields = ["id", "name", "kind", "node_id", "node_name", "archived", "created_at", "jobs"]


class BatchCreateSerializer(serializers.Serializer):
    kind = serializers.CharField()
    name = serializers.CharField(max_length=100)
    files = serializers.ListField(child=serializers.FileField(), allow_empty=False)
    node = serializers.UUIDField(required=False, allow_null=True)   # 指定設備;省略代表由平台分配

    def validate_kind(self, value):
        """只接受目前已有 worker 容器的任務類型;規劃中的類型先於目錄公告(§4.1)。"""
        if value not in TASKS:
            raise serializers.ValidationError("未知的任務類型")
        if value not in AVAILABLE_KINDS:
            raise serializers.ValidationError(f"{TASKS[value]['label']} 仍在準備中,尚未開放送出")
        return value

    def validate_files(self, files):
        if len(files) > settings.MAX_BATCH_FILES:
            raise serializers.ValidationError(f"每批最多 {settings.MAX_BATCH_FILES} 個檔案")
        total = 0
        for uploaded in files:
            if uploaded.size > settings.MAX_FILE_BYTES:
                raise serializers.ValidationError(f"{uploaded.name} 超過單檔上限")
            total += uploaded.size
        if total > settings.MAX_BATCH_BYTES:
            raise serializers.ValidationError("整批檔案超過總量上限")
        return files

    def validate(self, attrs):
        if attrs["kind"] == "upscale":
            for uploaded in attrs["files"]:
                self.check_image(uploaded)
        if attrs.get("node"):
            node = Node.objects.filter(pk=attrs["node"], revoked=False).first()
            if node is None:
                raise serializers.ValidationError({"node": "找不到這台設備"})
            if not capability_verified(attrs["kind"], (node.capabilities or {}).get(attrs["kind"])):
                raise serializers.ValidationError({"node": f"{node.name} 尚未通過 {TASKS[attrs['kind']]['label']} 的自我測試"})
            attrs["node"] = node
        return attrs

    @staticmethod
    def check_image(uploaded):
        """放大任務只收圖片,並限制原圖尺寸,避免單一工作耗盡顯示記憶體。"""
        from PIL import Image, UnidentifiedImageError

        try:
            with Image.open(uploaded) as image:
                width, height = image.size
        except (UnidentifiedImageError, OSError):
            raise serializers.ValidationError(f"{uploaded.name} 不是可讀的圖片") from None
        finally:
            uploaded.seek(0)

        limit_width, limit_height = settings.MAX_IMAGE_SIZE
        if width > limit_width or height > limit_height:
            raise serializers.ValidationError(
                f"{uploaded.name} 超過 {limit_width}×{limit_height} 的尺寸上限",
            )


class EventSerializer(serializers.ModelSerializer):
    class Meta:
        model = Event
        fields = ["id", "kind", "message", "created_at"]


class PairSerializer(serializers.Serializer):
    code = serializers.CharField(min_length=8, max_length=64)
    name = serializers.CharField(max_length=60)
    gpu_uuid = serializers.RegexField(r"^[A-Za-z0-9_-]+$", max_length=100)
    gpu_name = serializers.CharField(max_length=120)
    memory_mb = serializers.IntegerField(min_value=1, max_value=1_000_000)
    capabilities = serializers.JSONField(validators=[validate_capabilities])
    environment = serializers.JSONField(required=False, default=dict)


class HeartbeatSerializer(serializers.Serializer):
    attempt_id = serializers.UUIDField(required=False, allow_null=True)
    rental_id = serializers.UUIDField(required=False, allow_null=True)
    local_enabled = serializers.BooleanField(default=False)
    capabilities = serializers.JSONField(required=False, default=dict, validators=[validate_capabilities])
    environment = serializers.JSONField(required=False, default=dict)
    telemetry = serializers.JSONField(required=False, default=dict)
    stage = serializers.ChoiceField(choices=STAGES + RENTAL_STAGES, required=False, allow_null=True)
    progress = serializers.FloatField(min_value=0, max_value=1, required=False, allow_null=True)


class AssignmentSerializer(serializers.Serializer):
    """POST /api/agent/claim 的回傳內容,欄位名稱須與 Agent 端一致。"""

    attempt_id = serializers.UUIDField()
    job_id = serializers.UUIDField()
    kind = serializers.ChoiceField(choices=KIND_CHOICES)
    profile = serializers.CharField()
    input_url = serializers.CharField()
    input_bytes = serializers.IntegerField()
    lease_seconds = serializers.FloatField()


class HeartbeatResponseSerializer(serializers.Serializer):
    stop = serializers.BooleanField()
    lease_seconds = serializers.FloatField()
    sharing = serializers.BooleanField()
    within_schedule = serializers.BooleanField()


class AttemptFailSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=400)


class AIAssistRequestSerializer(serializers.Serializer):
    message = serializers.CharField()              # 自然語言需求描述


class AIAssistResponseSerializer(serializers.Serializer):
    reply = serializers.CharField()                # 給使用者的自然語言回覆
    batch = BatchSerializer(allow_null=True)       # 若助理代為送出批次則帶回


class RentalSerializer(serializers.ModelSerializer):
    """互動式租借的回傳格式(§4.10)。連線資訊只會出現在租借者本人的資料中。"""

    node_name = serializers.CharField(source="node.name", read_only=True, default=None)
    workspace_label = serializers.SerializerMethodField()
    seconds_left = serializers.SerializerMethodField()

    class Meta:
        model = Rental
        fields = [
            "id", "workspace", "workspace_label", "image", "entry", "includes",
            "minutes", "purpose", "status", "stage", "progress", "prepared",
            "node_name", "connect_url", "connect_token", "connection", "seconds_left",
            "created_at", "started_at", "expires_at", "ended_at", "end_reason",
        ]

    entry = serializers.SerializerMethodField()
    includes = serializers.SerializerMethodField()

    def get_workspace_label(self, rental) -> str:
        return WORKSPACES.get(rental.workspace, {}).get("label", rental.workspace)

    def get_entry(self, rental) -> str:
        return WORKSPACES.get(rental.workspace, {}).get("entry", "shell")

    def get_includes(self, rental) -> list:
        return WORKSPACES.get(rental.workspace, {}).get("includes", [])

    def get_seconds_left(self, rental) -> float | None:
        if rental.status != Rental.Status.ACTIVE or rental.expires_at is None:
            return None
        return max(0.0, (rental.expires_at - timezone.now()).total_seconds())


class RentalCreateSerializer(serializers.Serializer):
    workspace = serializers.ChoiceField(choices=list(WORKSPACES))
    # 可送出的環境另於 rentals.request_rental 檢查(未建置完成的環境回 ENVIRONMENT_NOT_READY)
    minutes = serializers.IntegerField(min_value=10, max_value=settings.RENTAL_MAX_MINUTES)
    purpose = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")


class RentalAssignmentSerializer(serializers.Serializer):
    """POST /api/agent/rentals/claim 的回傳內容,欄位名稱須與 Agent 端一致。

    `prepare` 為 true 時,Agent 須先建置該環境(拉映像、下載模型、CUDA 自我測試)再啟動容器。
    """

    rental_id = serializers.UUIDField()
    workspace = serializers.CharField()
    kind = serializers.CharField(allow_null=True)
    image = serializers.CharField()
    entry = serializers.CharField()
    prepare = serializers.BooleanField()
    minutes = serializers.IntegerField()
    lease_seconds = serializers.FloatField()


class RentalReadySerializer(serializers.Serializer):
    connect_url = serializers.CharField(max_length=300)
    connect_token = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    connection = serializers.JSONField(required=False, default=dict)


class RentalEndedSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")


class AdminUserSerializer(serializers.ModelSerializer):
    """管理台的帳號列表(README §4.12)。統計欄位由 view 以 annotate 帶入。"""

    is_admin = serializers.BooleanField(source="is_staff", read_only=True)
    jobs_total = serializers.SerializerMethodField()
    jobs_today = serializers.SerializerMethodField()
    nodes_total = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id", "student_id", "name", "role", "email", "is_active", "is_admin",
            "max_running", "daily_limit", "date_joined", "last_login",
            "jobs_total", "jobs_today", "nodes_total",
        ]

    def get_jobs_total(self, user) -> int:
        return getattr(user, "jobs_total", 0)

    def get_jobs_today(self, user) -> int:
        return getattr(user, "jobs_today", 0)

    def get_nodes_total(self, user) -> int:
        return getattr(user, "nodes_total", 0)


class AdminUserUpdateSerializer(serializers.Serializer):
    is_active = serializers.BooleanField(required=False)
    role = serializers.ChoiceField(choices=User.Role.choices, required=False)
    max_running = serializers.IntegerField(min_value=1, max_value=32, required=False)
    daily_limit = serializers.IntegerField(min_value=1, max_value=10000, required=False)
    is_admin = serializers.BooleanField(required=False)
