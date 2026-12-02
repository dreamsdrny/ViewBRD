// ViewBRD standalone compatibility, GPL-3.0-or-later.
#pragma once
#include "string_any_map.h"
class IO_ERROR:public std::runtime_error {
public:
    explicit IO_ERROR(const std::string& s):std::runtime_error(s){}
    const char* What()const{return what();}
};
#define THROW_IO_ERROR(msg) throw IO_ERROR(msg)
#define THROW_IO_ERRORF(fmt,...) throw IO_ERROR(wxString::Format(fmt,__VA_ARGS__))
