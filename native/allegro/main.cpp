// ViewBRD independent BRD bridge. GPL-3.0-or-later, 2026-11-20.
#include "convert/allegro_parser.h"
#include "geometry.h"
#include <iostream>
#include <fstream>
#include <filesystem>
#include <iomanip>
#include <cmath>
#ifdef _WIN32
#include <io.h>
#include <fcntl.h>
#endif
using namespace ALLEGRO;

// Keep in sync with viewbrd.domain.limits.MAX_INPUT_BYTES (2 GB).
static constexpr size_t kMaxInputBytes=size_t(2)*1024*1024*1024;

static void str(std::ostream& out,const std::string& s){
    out<<'"';for(unsigned char c:s){
        if(c=='"'||c=='\\')out<<'\\'<<c;
        else if(c<32 || c>=128)out<<"\\u00"<<std::hex<<std::setw(2)<<std::setfill('0')<<int(c)<<std::dec;
        else out<<c;
    }out<<'"';
}
template<class T>static const T* get(const BRD_DB& db,uint32_t key){
    auto b=db.GetObjectByKey(key);auto v=dynamic_cast<const BLOCK<T>*>(b);return v?&v->GetData():nullptr;
}
template<class T>static const T& data(const BLOCK_BASE& b){return dynamic_cast<const BLOCK<T>&>(b).GetData();}
template<class T>static void array(std::ostream& o,const T& values){o<<'[';bool first=true;for(auto v:values){if(!first)o<<',';first=false;o<<v;}o<<']';}
static void layer(std::ostream& o,LAYER_INFO l){o<<",\"layer\":["<<int(l.m_Class)<<','<<int(l.m_Subclass)<<']';}

static void exportDB(const BRD_DB& db,std::ostream& o,bool writeMap=false,size_t objectEnd=0){
    o<<std::setprecision(16)<<"{\"schema\":\"viewbrd-allegro-raw-1\",\"magic\":"<<db.m_Header->m_Magic
     <<",\"parsed_blocks_total\":"<<db.GetObjectCount()<<",\"units\":"<<int(db.m_Header->m_BoardUnits)<<",\"divisor\":"<<db.m_Header->m_UnitsDivisor
     <<",\"version\":";str(o,std::string(db.m_Header->m_AllegroVersion.data(),60));
    if(writeMap){
        o<<",\"write_map\":[";bool mf=true;
        for(size_t i=0;i<db.m_Blocks.size();++i){const auto& b=*db.m_Blocks[i];
            if(!mf)o<<',';mf=false;
            size_t start=b.GetOffset()-1;
            size_t end=i+1<db.m_Blocks.size()?db.m_Blocks[i+1]->GetOffset()-1:objectEnd;
            o<<"{\"type\":"<<unsigned(b.GetBlockType())<<",\"key\":"<<b.GetKey()<<",\"offset\":"<<start<<",\"end\":"<<end<<'}';
        }o<<']';
    }
    o<<",\"layer_map\":[";bool first=true;
    for(size_t i=0;i<db.m_Header->m_LayerMap.size();++i){
        auto l=get<BLK_0x2A_LAYER_LIST>(db,db.m_Header->m_LayerMap[i].m_LayerList0x2A);if(!l)continue;
        if(!first)o<<',';first=false;o<<"{\"class\":"<<i<<",\"entries\":[";bool efirst=true;
        if(l->m_RefEntries.has_value())for(auto& e:*l->m_RefEntries){if(!efirst)o<<',';efirst=false;
            o<<"{\"name\":";str(o,db.GetString(e.mLayerNameId));o<<",\"flags\":"<<e.m_Properties<<'}';}
        if(l->m_NonRefEntries.has_value())for(auto& e:*l->m_NonRefEntries){if(!efirst)o<<',';efirst=false;
            o<<"{\"name\":";str(o,e.m_Name);o<<",\"flags\":"<<e.m_Properties<<'}';}
        o<<"]}";
    }
    o<<"],\"strings\":{";first=true;for(auto& [k,v]:db.m_StringTable){if(!first)o<<',';first=false;str(o,std::to_string(k));o<<':';str(o,v);}o<<"},\"blocks\":[";
    first=true;
    for(auto& ptr:db.m_Blocks){const auto& b=*ptr;unsigned type=b.GetBlockType();
        if(type!=1 && type!=4 && type!=5 && type!=6 && type!=7 && type!=8 && type!=0xd && type!=0xe && type!=0x14 &&
           type!=0x15 && type!=0x16 && type!=0x17 && type!=0x1b && type!=0x1c && type!=0x24 && type!=0x28 &&
           type!=0x2b && type!=0x2c && type!=0x2d && type!=0x30 && type!=0x31 && type!=0x32 && type!=0x33 && type!=0x34 && type!=0x36 && type!=0x37)continue;
        if(!first)o<<',';first=false;
        o<<"{\"type\":"<<type<<",\"key\":"<<b.GetKey()<<",\"next\":"<<b.GetNext();
        switch(type){
        case 1:{auto& v=data<BLK_0x01_ARC>(b);o<<",\"parent\":"<<v.m_Parent<<",\"width\":"<<v.m_Width
            <<",\"start\":["<<v.m_StartX<<','<<v.m_StartY<<"],\"end\":["<<v.m_EndX<<','<<v.m_EndY
            <<"],\"center\":["<<v.m_CenterX<<','<<v.m_CenterY<<"],\"radius\":"<<v.m_Radius<<",\"cw\":"<<((v.m_SubType&0x40)?"true":"false");break;}
        case 4:{auto& v=data<BLK_0x04_NET_ASSIGNMENT>(b);o<<",\"net\":"<<v.m_Net<<",\"item\":"<<v.m_ConnItem;break;}
        case 5:{auto& v=data<BLK_0x05_TRACK>(b);layer(o,v.m_Layer);o<<",\"assignment\":"<<v.m_NetAssignment<<",\"segments\":"<<v.m_FirstSegPtr;break;}
        case 6:{auto& v=data<BLK_0x06_COMPONENT>(b);o<<",\"symbol\":"<<v.m_SymbolName<<",\"instance\":"<<v.m_FirstInstPtr;break;}
        case 7:{auto& v=data<BLK_0x07_COMPONENT_INST>(b);o<<",\"refdes\":"<<v.m_RefDesStrPtr<<",\"footprint\":"<<v.m_FpInstPtr;break;}
        case 8:{auto& v=data<BLK_0x08_PIN_NUMBER>(b);o<<",\"name\":"<<v.GetStrPtr();break;}
        case 0xd:{auto& v=data<BLK_0x0D_PAD>(b);o<<",\"name\":"<<v.m_NameStrId<<",\"x\":"<<v.m_CoordsX<<",\"y\":"<<v.m_CoordsY<<",\"padstack\":"<<v.m_PadStack<<",\"rotation\":"<<v.m_Rotation;break;}
        case 0xe:{auto& v=data<BLK_0x0E_RECT>(b);layer(o,v.m_Layer);o<<",\"parent\":"<<v.m_FpPtr<<",\"coords\":";array(o,v.m_Coords);o<<",\"rotation\":"<<v.m_Rotation;break;}
        case 0x14:{auto& v=data<BLK_0x14_GRAPHIC>(b);layer(o,v.m_Layer);o<<",\"parent\":"<<v.m_Parent<<",\"segments\":"<<v.m_SegmentPtr;break;}
        case 0x15:case 0x16:case 0x17:{auto& v=data<BLK_0x15_16_17_SEGMENT>(b);o<<",\"parent\":"<<v.m_Parent<<",\"width\":"<<v.m_Width<<",\"start\":["<<v.m_StartX<<','<<v.m_StartY<<"],\"end\":["<<v.m_EndX<<','<<v.m_EndY<<']';break;}
        case 0x1b:{auto& v=data<BLK_0x1B_NET>(b);o<<",\"name\":"<<v.m_NetName<<",\"assignment\":"<<v.m_Assignment;break;}
        case 0x1c:{auto& v=data<BLK_0x1C_PADSTACK>(b);o<<",\"name\":"<<v.m_PadStr<<",\"start_layer\":"<<int(v.m_StartLayer)<<",\"layer_count\":"<<v.GetLayerCount()
            <<",\"fixed\":"<<v.m_NumFixedCompEntries<<",\"stride\":"<<v.m_NumCompsPerLayer<<",\"drill\":"<<v.GetDrillSize()<<",\"plated\":"<<(v.IsPlated()?"true":"false");
            std::visit([&](auto& h){o<<",\"slot\":["<<h.m_SlotX<<','<<h.m_SlotY<<']';},v.m_Header);
            o<<",\"components\":[";bool cfirst=true;for(auto& c:v.m_Components){if(!cfirst)o<<',';cfirst=false;
                o<<"{\"type\":"<<int(c.m_Type)<<",\"w\":"<<c.m_W<<",\"h\":"<<c.m_H<<",\"x\":"<<c.m_OffsetX<<",\"y\":"<<c.m_OffsetY<<",\"z\":"<<c.m_Z1.value_or(0)<<",\"shape\":"<<c.m_ShapePtr<<'}';}o<<']';break;}
        case 0x24:{auto& v=data<BLK_0x24_RECT>(b);layer(o,v.m_Layer);o<<",\"coords\":";array(o,v.m_Coords);o<<",\"rotation\":"<<v.m_Rotation;break;}
        case 0x28:{auto& v=data<BLK_0x28_SHAPE>(b);layer(o,v.m_Layer);o<<",\"segments\":"<<v.m_FirstSegmentPtr<<",\"holes\":"<<v.m_FirstKeepoutPtr<<",\"table\":"<<v.GetTablePtr()<<",\"parent\":"<<v.m_Ptr1<<",\"coords\":";array(o,v.m_Coords);break;}
        case 0x2b:{auto& v=data<BLK_0x2B_FOOTPRINT_DEF>(b);o<<",\"name\":"<<v.m_FpStrRef<<",\"instance\":"<<v.m_FirstInstPtr<<",\"coords\":";array(o,v.m_Coords);break;}
        case 0x2c:{auto& v=data<BLK_0x2C_TABLE>(b);o<<",\"name\":"<<v.m_StringPtr<<",\"ptrs\":["<<v.m_Ptr1<<','<<v.m_Ptr2<<','<<v.m_Ptr3<<']';break;}
        case 0x2d:{auto& v=data<BLK_0x2D_FOOTPRINT_INST>(b);o<<",\"side\":"<<int(v.m_Layer)<<",\"ref\":"<<v.GetInstRef()<<",\"rotation\":"<<v.m_Rotation<<",\"x\":"<<v.m_CoordX<<",\"y\":"<<v.m_CoordY<<",\"graphics\":"<<v.m_GraphicPtr<<",\"pads\":"<<v.m_FirstPadPtr<<",\"text\":"<<v.m_TextPtr;break;}
        case 0x30:{auto& v=data<BLK_0x30_STR_WRAPPER>(b);layer(o,v.m_Layer);o<<",\"graphic\":"<<v.m_StrGraphicPtr<<",\"x\":"<<v.m_CoordsX<<",\"y\":"<<v.m_CoordsY<<",\"rotation\":"<<v.m_Rotation;
            auto font=v.m_Font.value_or(v.m_Font16x.value_or({}));o<<",\"font\":"<<int(font.m_Key)<<",\"align\":"<<int(font.m_Alignment)<<",\"mirror\":"<<int(font.m_Reversal);break;}
        case 0x31:{auto& v=data<BLK_0x31_SGRAPHIC>(b);o<<",\"value\":";str(o,v.m_Value);break;}
        case 0x32:{auto& v=data<BLK_0x32_PLACED_PAD>(b);layer(o,v.m_Layer);o<<",\"assignment\":"<<v.m_NetPtr<<",\"pad\":"<<v.m_PadPtr<<",\"parent\":"<<v.m_ParentFp<<",\"pin\":"<<v.m_PtrPinNumber<<",\"next_fp\":"<<v.m_NextInFp<<",\"coords\":";array(o,v.m_Coords);break;}
        case 0x33:{auto& v=data<BLK_0x33_VIA>(b);layer(o,v.m_LayerInfo);o<<",\"assignment\":"<<v.m_NetPtr<<",\"x\":"<<v.m_CoordsX<<",\"y\":"<<v.m_CoordsY<<",\"padstack\":"<<v.m_Padstack;break;}
        case 0x34:{auto& v=data<BLK_0x34_KEEPOUT>(b);layer(o,v.m_Layer);o<<",\"segments\":"<<v.m_FirstSegmentPtr<<",\"parent\":"<<v.m_Ptr1;break;}
        case 0x36:{auto& v=data<BLK_0x36_DEF_TABLE>(b);o<<",\"definition_code\":"<<v.m_Code<<",\"definition_count\":"<<v.m_Count<<",\"fonts\":[";bool ff=true;
            for(auto& item:v.m_Items)if(auto font=std::get_if<BLK_0x36_DEF_TABLE::FontDef_X08>(&item)){if(!ff)o<<',';ff=false;o<<"{\"h\":"<<font->m_CharHeight<<",\"w\":"<<font->m_CharWidth<<'}';}o<<']';break;}
        case 0x37:{auto& v=data<BLK_0x37_PTR_ARRAY>(b);o<<",\"ptrs\":";array(o,v.m_Ptrs);break;}
        }
        o<<'}';
    }o<<"]}";
}
int main(int argc,char** argv){
    try{
        if(argc==2 && std::string(argv[1])=="--capabilities"){
            std::cout<<"viewbrd-allegro-raw-1 write-map-1 scene-1\n";return 0;
        }
        bool scene=argc==4 && std::string(argv[3])=="--scene";
        bool writeMap=argc==4 && std::string(argv[3])=="--write-map";
        if(argc!=3 && !scene && !writeMap)throw std::runtime_error("usage: viewbrd_allegro input.brd output.json [--write-map|--scene]");
        std::vector<uint8_t> bytes;
        if(std::string(argv[1])=="-"){
#ifdef _WIN32
            _setmode(_fileno(stdin),_O_BINARY);_setmode(_fileno(stdout),_O_BINARY);
#endif
            char buffer[65536];while(std::cin){std::cin.read(buffer,sizeof(buffer));auto count=std::cin.gcount();
                if(bytes.size()+size_t(count)>kMaxInputBytes)throw std::runtime_error("Input exceeds 2 GB");
                bytes.insert(bytes.end(),buffer,buffer+count);}
        }else{
            std::ifstream f(argv[1],std::ios::binary|std::ios::ate);
            if(!f)throw std::runtime_error("Cannot open board");
            auto size=f.tellg();if(size<=0 || size>std::streamoff(kMaxInputBytes))throw std::runtime_error("Invalid file size");
            bytes.resize(static_cast<size_t>(size));f.seekg(0);f.read(reinterpret_cast<char*>(bytes.data()),size);
        }
        ALLEGRO::FILE_STREAM stream(bytes.data(),bytes.size());ALLEGRO::PARSER parser(stream,nullptr);
        auto db=parser.Parse();
        if(db->m_Header->m_FileRole!=1)throw std::runtime_error("This is not a board database (BRD file role required)");
        if(scene){
            if(std::string(argv[2])=="-")exportScene(*db,std::cout);
            else{
                std::ofstream output(argv[2],std::ios::binary);if(!output)throw std::runtime_error("Cannot create output");
                exportScene(*db,output);output.flush();if(!output)throw std::runtime_error("Cannot write output");
            }
            std::cerr<<"Converted "<<db->GetObjectCount()<<" blocks to native scene\n";
            return 0;
        }
        size_t objectEnd=bytes.size();
        if(writeMap && !db->m_Blocks.empty()){
            ALLEGRO::FILE_STREAM tail(bytes.data(),bytes.size());
            tail.Seek(db->m_Blocks.back()->GetOffset()-1);
            ALLEGRO::BLOCK_PARSER lastParser(tail,db->m_FmtVer,db->m_Header->Get_0x27_End());
            bool ended=false;auto last=lastParser.ParseBlock(ended);
            if(!last || ended)throw std::runtime_error("Cannot locate final object extent");
            objectEnd=tail.Position();
        }
        if(std::string(argv[2])=="-")exportDB(*db,std::cout,writeMap,objectEnd);
        else{
            std::ofstream output(argv[2],std::ios::binary);if(!output)throw std::runtime_error("Cannot create output");
            exportDB(*db,output,writeMap,objectEnd);output.flush();if(!output)throw std::runtime_error("Cannot write output");
        }
        std::cerr<<"Parsed "<<db->GetObjectCount()<<" blocks, "<<db->m_StringTable.size()<<" strings\n";
        return 0;
    }catch(const std::exception& e){std::cerr<<e.what()<<"\n";return 1;}
}
