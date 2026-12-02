// ViewBRD standalone compatibility, GPL-3.0-or-later.
#pragma once
struct PROGRESS_REPORTER {
    void AddPhases(int){}
    void AdvancePhase(const char*){}
    void SetMaxProgress(int){}
    void AdvanceProgress(){}
    void KeepRefreshing(){}
};
