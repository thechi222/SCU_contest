# 2026-10-28交付更新

本輪改動／核心函式見[實作報告](../CPU_TCP_DEVELOPMENT_REPORT_2026-10-28.md)，
精確相對原交付的Hash差異見[來源差異](../evidence-2026-10-28/SOURCE_CHANGES.json)。
來源清單是完整性證據，不是解除快照BLOCKED或公開部署的資格。

以下是原交付的歷史變更紀錄。

---

# 逐檔異動清單

2026-10-27快照，比較上一階段GPU_RENT_HTTP。最新部署狀態為BLOCKED，詳見續作報告；原ZIP保留。

| 檔案 | 狀態 |
|---|---|
| `config/jupyter_asgi.py` | 新增 |
| `config/jupyter_settings.py` | 新增 |
| `config/jupyter_test_settings.py` | 新增 |
| `config/jupyter_urls.py` | 新增 |
| `config/settings.py` | 修改 |
| `docker/jupyter-cpu/approved-profile.json` | 新增 |
| `docker/jupyter-cpu/candidate-image.json` | 新增 |
| `docker/jupyter-cpu/check_kernel.py` | 新增 |
| `docker/jupyter-cpu/Dockerfile` | 新增 |
| `docker/jupyter-cpu/OS_REVIEW_2026-10-27.md` | 新增 |
| `docker/jupyter-cpu/probe.py` | 新增 |
| `docker/jupyter-cpu/provision.py` | 新增 |
| `docker/jupyter-cpu/requirements.in` | 新增 |
| `docker/jupyter-cpu/requirements.lock` | 新增 |
| `docker/jupyter-cpu/runtime.py` | 新增 |
| `docker/security/LICENSE` | 新增 |
| `docker/security/seccomp.json` | 新增 |
| `docker/security/SOURCE.md` | 新增 |
| `docker/web/Dockerfile` | 新增 |
| `docker/web/serve.py` | 新增 |
| `docs/HTTP_INGRESS_REVISION.md` | 新增 |
| `docs/JUPYTER_IMPLEMENTATION_LEDGER.md` | 新增 |
| `docs/superpowers/plans/2026-10-23-jupyter-cpu.md` | 新增 |
| `evidence/2026-10-27-e2e-1.json` | 新增 |
| `evidence/2026-10-27-e2e-2.json` | 新增 |
| `evidence/2026-10-27-e2e-3.json` | 新增 |
| `evidence/2026-10-27-e2e-4.json` | 新增 |
| `evidence/2026-10-27-image-a4.json` | 新增 |
| `evidence/2026-10-27-jupyter-os.json` | 新增 |
| `evidence/2026-10-27-new-tests.log` | 新增 |
| `evidence/2026-10-27-original76.log` | 新增 |
| `evidence/2026-10-27-os-review.md` | 新增 |
| `evidence/2026-10-27-python-agent-audit.json` | 新增 |
| `evidence/2026-10-27-python-jupyter-audit.json` | 新增 |
| `evidence/2026-10-27-python-web-audit.json` | 新增 |
| `evidence/2026-10-27-source-checks.json` | 新增 |
| `evidence/2026-10-27-trivy-db.json` | 新增 |
| `evidence/2026-10-27-web-os.json` | 新增 |
| `evidence/2026-10-27-web-qualification.json` | 新增 |
| `evidence/e2e-preflight-blocked.json` | 新增 |
| `evidence/full-legacy-docker-tests.log` | 新增 |
| `evidence/history-image-a2-failure.json` | 新增 |
| `evidence/history-readonly-provision-failure.json` | 新增 |
| `evidence/jupyter-image-a3.json` | 新增 |
| `evidence/new-tests.log` | 新增 |
| `evidence/original-76-docker.log` | 新增 |
| `evidence/os-audit-blocked.log` | 新增 |
| `evidence/preservation-audit.json` | 新增 |
| `evidence/python-audit.json` | 新增 |
| `evidence/python-audit.log` | 新增 |
| `evidence/source-checks.json` | 新增 |
| `evidence/web-image-qualification.json` | 新增 |
| `gpu_hosts/docker_provision.py` | 新增 |
| `gpu_hosts/jupyter_agent.py` | 新增 |
| `gpu_hosts/jupyter_executor.py` | 新增 |
| `gpu_hosts/jupyter_journal.py` | 新增 |
| `gpu_hosts/jupyter_profile.py` | 新增 |
| `gpu_hosts/jupyter_stop_executor.py` | 新增 |
| `gpu_hosts/jupyter_watchdog.py` | 新增 |
| `gpu_hosts/services.py` | 修改 |
| `gpu_hosts/test_docker_provision.py` | 新增 |
| `gpu_hosts/test_jupyter_agent.py` | 新增 |
| `gpu_hosts/test_jupyter_executor.py` | 新增 |
| `gpu_hosts/test_jupyter_image.py` | 新增 |
| `gpu_hosts/test_jupyter_profile.py` | 新增 |
| `gpu_hosts/test_jupyter_watchdog.py` | 新增 |
| `gpu_hosts/test_workspace_store.py` | 新增 |
| `gpu_hosts/workspace_store.py` | 新增 |
| `notebooks/__init__.py` | 新增 |
| `notebooks/access.py` | 新增 |
| `notebooks/agent_views.py` | 新增 |
| `notebooks/apps.py` | 新增 |
| `notebooks/kernel_protocol.py` | 新增 |
| `notebooks/maintenance.py` | 新增 |
| `notebooks/management/__init__.py` | 新增 |
| `notebooks/management/commands/__init__.py` | 新增 |
| `notebooks/management/commands/enable_jupyter_policy.py` | 新增 |
| `notebooks/management/commands/expire_jupyter_e2e.py` | 新增 |
| `notebooks/management/commands/seed_jupyter.py` | 新增 |
| `notebooks/migrations/0001_initial.py` | 新增 |
| `notebooks/migrations/__init__.py` | 新增 |
| `notebooks/models.py` | 新增 |
| `notebooks/proxy.py` | 新增 |
| `notebooks/proxy_policy.py` | 新增 |
| `notebooks/readiness.py` | 新增 |
| `notebooks/services.py` | 新增 |
| `notebooks/test_access.py` | 新增 |
| `notebooks/test_proxy.py` | 新增 |
| `notebooks/test_proxy_policy.py` | 新增 |
| `notebooks/test_readiness.py` | 新增 |
| `notebooks/test_router.py` | 新增 |
| `notebooks/test_services.py` | 新增 |
| `notebooks/urls.py` | 新增 |
| `notebooks/views.py` | 新增 |
| `notebooks/workspaces.py` | 新增 |
| `PHASE5_JUPYTER_CPU_REPORT.md` | 新增 |
| `PHASE5_RESUMED_REPORT_2026-10-27.md` | 新增 |
| `README_JUPYTER_CPU.md` | 新增 |
| `rentals/forms.py` | 修改 |
| `rentals/services/scheduler.py` | 修改 |
| `rentals/templates/rentals/detail.html` | 修改 |
| `rentals/views.py` | 修改 |
| `requirements-agent.in` | 新增 |
| `requirements-agent.lock` | 新增 |
| `requirements-web.in` | 新增 |
| `requirements-web.lock` | 新增 |
| `tools/jupyter_deploy.py` | 新增 |
| `tools/jupyter_support.py` | 新增 |
| `tools/prepare_jupyter.py` | 新增 |
| `tools/run_jupyter_agent.py` | 新增 |
| `tools/run_jupyter_e2e.py` | 新增 |
| `tools/run_jupyter_watchdog.py` | 新增 |
| `tools/test_jupyter.py` | 新增 |
| `tools/test_prepare_jupyter.py` | 新增 |
| `tools/test_web_bootstrap.py` | 新增 |
| `tools/verify_jupyter_image.py` | 新增 |
