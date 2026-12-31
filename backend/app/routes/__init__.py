"""HTTP 路由分组，按领域拆成独立模块，由 api.create_app 统一挂载"""

from . import model, reports, rules, system, tasks

ROUTERS = (system.router, tasks.router, reports.router, rules.router, model.router)
