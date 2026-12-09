"""
任务状态机基类：所有日常任务继承这个类
"""
import time
import logging
from datetime import datetime


class TaskResult:
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"


class BaseTask:
    """任务基类，提供日志、计时、异常处理"""

    def __init__(self, name, vision, actions, config):
        self.name = name
        self.vision = vision
        self.actions = actions
        self.config = config
        self.logger = self._setup_logger()

    def _setup_logger(self):
        logger = logging.getLogger(self.name)
        logger.setLevel(logging.INFO)
        if not logger.handlers:
            fh = logging.FileHandler(f"logs/run_{datetime.now():%Y%m%d}.log", encoding="utf-8")
            fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
            logger.addHandler(fh)
            ch = logging.StreamHandler()
            ch.setFormatter(logging.Formatter("[%(levelname)s] %(message)s"))
            logger.addHandler(ch)
        return logger

    def run(self):
        """执行任务，子类重写 run_task 即可"""
        self.logger.info(f"===== 任务开始: {self.name} =====")
        start = time.time()
        try:
            result = self.run_task()
        except Exception as e:
            self.logger.error(f"任务异常: {e}", exc_info=True)
            result = TaskResult.FAILED
        elapsed = time.time() - start
        self.logger.info(f"===== 任务结束: {self.name} 结果={result} 耗时={elapsed:.1f}s =====")
        return result

    def run_task(self):
        raise NotImplementedError("子类必须实现 run_task")
