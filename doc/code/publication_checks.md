# Publication checks

The exported component passes 24 offline behavioral tests, package-wheel construction, configuration readback, historical result readback, and teacher/training help dispatch. These checks use the pinned tool catalogs and small synthetic histories. They do not rerun GPU training or paid solver evaluation.

EverResearch source placement has been applied to base, data, model, task, configuration, and result files. One checker exception is retained: `maintain-github` requires `README.zh-CN.md`, while the older layout check only whitelists `README.md`. Historical directories inherited from main are outside this component check.

The dependency scan identifies original archive and source-snapshot readers that need the historical identity and baseline directories. Those requirements are documented in the environment guide; this publication does not claim that the compact result summary can replace them.
