#pragma once
#include <chrono>
struct THROTTLE {explicit THROTTLE(std::chrono::milliseconds){} bool Ready()const{return true;}};
