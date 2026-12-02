// ViewBRD standalone compatibility, 2026-11-20. GPL-3.0-or-later.
#pragma once
#include <string>
#include <cstdio>
#include <stdexcept>
#include <utility>
class wxString : public std::string {
public:
    using std::string::string;
    wxString(const std::string& s):std::string(s){}
    wxString(std::string&& s):std::string(std::move(s)){}
    static const char* arg(const wxString& s){return s.c_str();}
    static const char* arg(const std::string& s){return s.c_str();}
    template<class T> static T arg(T x){return x;}
    template<class... A> static wxString Format(const char* fmt,const A&... a){
        if constexpr(sizeof...(A)==0)return wxString(fmt);
        else {
        int n=std::snprintf(nullptr,0,fmt,arg(a)...);
        if(n<0 || n>1000000)return "format error";
        std::string out(size_t(n)+1,'\0');std::snprintf(out.data(),out.size(),fmt,arg(a)...);out.resize(n);return out;
        }
    }
    wxString& Trim(){while(!empty() && (back()=='\0' || back()==' ' || back()=='\n' || back()=='\r'))pop_back();return *this;}
};
using wxChar=char;
#define wxT(x) x
#define _(x) x
#define wxASSERT(x) do{if(!(x))throw std::runtime_error("Parser assertion: " #x);}while(0)
#define wxASSERT_MSG(x,msg) do{if(!(x))throw std::runtime_error(msg);}while(0)
#define wxFAIL_MSG(msg) throw std::runtime_error(msg)
#define wxLogTrace(...) ((void)0)
struct wxLog{static bool IsAllowedTraceMask(const char*){return false;}};
