# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Local, project-scoped background fitting and preview jobs."""

import base64
from concurrent.futures import Future
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from uuid import uuid4

from studio_contract import MAX_CUBE_BYTES, ProjectError, require
MAX_JOBS = 32


@dataclass
class Job:
    project_id: str
    name: str
    storage: TemporaryDirectory
    job_id: str = field(default_factory=lambda: uuid4().hex)
    state: str = 'queued'
    progress: int = 0
    error: str = ''
    preview_error: str = ''
    preview_pending: bool = False
    preview_version: int = 0
    added_uid: int = 0
    previews: dict = field(default_factory=dict)
    result: dict = field(default_factory=dict)
    future: Future = None
    cancelled: bool = False

    @property
    def path(self):
        return Path(self.storage.name)


class LutJobs:
    def __init__(self, executor):
        self.executor = executor
        self.lock = Lock()
        self.jobs = {}

    def submit(self, studio, payload):
        files = payload.get('files')
        require(type(files) is list and 1 <= len(files) <= 16, '每批请选择 1–16 个 CUBE 文件。')
        inputs = []
        for entry in files:
            require(type(entry) is dict, '上传文件字段无效。')
            name, data = entry.get('name'), entry.get('data')
            require(type(name) is str and 1 <= len(name) <= 255 and name.lower().endswith('.cube')
                    and '/' not in name and '\\' not in name and not any(ord(c) < 32 or 0xd800 <= ord(c) <= 0xdfff for c in name),
                    '请上传有效的 .cube 文件名。')
            require(type(data) is str, 'CUBE 上传编码无效。')
            raw = base64.b64decode(data, validate=True)
            require(0 < len(raw) <= MAX_CUBE_BYTES, '单个 CUBE 文件须在 24 MiB 以内。')
            inputs.append((name, raw))
        with self.lock:
            available = MAX_JOBS - len(self.jobs)
            needed = max(0, len(inputs) - available)
            removable = [job for job in self.jobs.values()
                         if job.state in ('complete', 'error') and not job.preview_pending]
            require(needed <= len(removable), '拟合队列已满，请等待正在运行的任务。', 409)
            for job in removable[:needed]:
                self.jobs.pop(job.job_id).storage.cleanup()
            created = []
            uploads = studio.data_dir / 'uploads'
            uploads.mkdir(parents=True, exist_ok=True)
            try:
                for name, raw in inputs:
                    job = Job(studio.project_id, name, TemporaryDirectory(dir=uploads, prefix='fit-'))
                    created.append(job)
                    (job.path / 'source.cube').write_bytes(raw)
            except OSError:
                for job in created:
                    job.storage.cleanup()
                raise
            for job in created:
                self.jobs[job.job_id] = job
                self.schedule(job, self.fit)
            return [self.describe(job) for job in created]

    def schedule(self, job, work, *args):
        # Call with the queue lock held. Workers take the same lock before using the upload.
        job.future = self.executor.submit(work, job, *args)
        job.future.add_done_callback(lambda future: self.finish(job, future))

    def finish(self, job, future):
        # Future.cancel() invokes callbacks synchronously under the queue lock.
        if future.cancelled():
            return
        with self.lock:
            if job.future is future:
                job.future = None
                if job.cancelled:
                    job.storage.cleanup()

    @contextmanager
    def owned(self, studio, job_id):
        with self.lock:
            job = self.jobs.get(job_id)
            require(job is not None and job.project_id == studio.project_id, '拟合任务不存在。', 404)
            yield job

    def describe(self, job):
        previews = {}
        if job.previews:
            previews = {name: f'/api/lut/jobs/{job.job_id}/{name}.jpg?project_id={job.project_id}&v={job.preview_version}'
                        for name in job.previews}
        return dict(job_id=job.job_id, project_id=job.project_id, name=job.name,
                    status=job.state, progress=job.progress, error=job.error or None,
                    metrics=job.result.get('metrics'), previews=previews,
                    source_preview_url=previews.get('source'),
                    original_preview_url=previews.get('original'),
                    fitted_preview_url=previews.get('fitted'),
                    preview_pending=job.preview_pending, preview_error=job.preview_error or None,
                    added_uid=job.added_uid or None)

    def status(self, studio, job_id):
        with self.owned(studio, job_id) as job:
            return self.describe(job)

    def list(self, studio):
        with self.lock:
            return [self.describe(job) for job in self.jobs.values() if job.project_id == studio.project_id]

    def remove(self, studio, job_id):
        with self.owned(studio, job_id) as job:
            future = job.future
            if future is None or future.cancel() or future.done():
                job.storage.cleanup()
                job.future = None
            job.cancelled = True
            del self.jobs[job_id]

    def add(self, studio, items, revision):
        require(type(revision) is int and revision >= 0, '请求缺少项目 revision。')
        require(type(items) is list and 1 <= len(items) <= MAX_JOBS, '请选择已完成的拟合任务。')
        with self.lock:
            studio.check_revision(studio.read(), revision)
            selected, entries = {}, []
            for item in items:
                require(type(item) is dict and type(item.get('job_id')) is str, '拟合任务无效。')
                job_id = item['job_id']
                job = self.jobs.get(job_id)
                require(job is not None and job.project_id == studio.project_id, '拟合任务不存在。', 404)
                require(job.state == 'complete', '请等待拟合完成。', 409)
                require(not job.added_uid and job_id not in selected, '胶片已加入或任务重复。', 409)
                selected[job_id] = job
                fields = {key: item[key] for key in ('name', 'category', 'notes', 'icon', 'icon_design') if key in item}
                entries.append((job.result['profile'], fields))
            project, uids = studio.add_fits(entries, revision)
            for job, uid in zip(selected.values(), uids):
                job.added_uid = uid
            return project, uids

    def preview(self, studio, job_id, name):
        with self.owned(studio, job_id) as job:
            require(name in job.previews, '对比预览尚未生成。', 404)
            return job.previews[name]

    def update_progress(self, job, percent):
        with self.lock:
            if not job.cancelled:
                job.progress = min(percent, 95)

    def fit(self, job):
        with self.lock:
            if job.cancelled:
                return
            job.state = 'validating'
        try:
            from lut_fitter import fit_srgb_cube, validate_cube_srgb
            cube = validate_cube_srgb(job.path / 'source.cube')
            with self.lock:
                if job.cancelled:
                    return
                job.state = 'fitting'
            result = fit_srgb_cube(cube, lambda percent: self.update_progress(job, percent))
        except ImportError:
            error = '当前 Python 缺少拟合依赖 NumPy、SciPy 或 Pillow。请运行 pip install -r studio-lite/requirements-fit.txt 后重启 Studio。'
        except (ValueError, TypeError, RuntimeError, OSError) as exc:
            error = str(exc)
        else:
            with self.lock:
                if job.cancelled:
                    return
                job.result = dict(profile=result['profile'], metrics=result['metrics'])
                job.state = 'complete'
                job.progress = 100
                job.preview_pending = True
            self.render(job, None, cube)
            return
        with self.lock:
            if not job.cancelled:
                job.error, job.state = error, 'error'

    def render(self, job, photo, cube=None):
        with self.lock:
            if job.cancelled:
                return
        try:
            from lut_fitter import render_comparison_preview, validate_cube_srgb
            if cube is None:
                cube = validate_cube_srgb(job.path / 'source.cube')
            previews = render_comparison_preview(cube, job.result['profile'], photo)
            with self.lock:
                if not job.cancelled:
                    job.previews = previews
                    job.preview_version += 1
                    job.preview_pending = False
        except (ValueError, OSError, RuntimeError) as error:
            with self.lock:
                if not job.cancelled:
                    job.preview_error = str(error)
                    job.preview_pending = False

    def rerender(self, studio, job_id, photo):
        with self.owned(studio, job_id) as job:
            if job.state != 'complete' or job.preview_pending:
                raise ProjectError('请等待当前拟合或预览完成。', 409)
            job.preview_pending, job.preview_error = True, ''
            self.schedule(job, self.render, photo)
            return self.describe(job)

    def close(self):
        self.executor.shutdown(wait=True, cancel_futures=True)
        for job in self.jobs.values():
            job.storage.cleanup()
