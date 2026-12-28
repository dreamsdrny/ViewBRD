// ViewBRD CPU rasterizer and geometry picking. No Qt / Python ABI dependency.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <limits>
#include <new>
#include <vector>

#if defined(_WIN32)
#define API extern "C" __declspec(dllexport)
#else
#define API extern "C" __attribute__((visibility("default")))
#endif

struct Point { double x, y; };
struct Primitive {
    int object, layer, net, priority, type;
    uint32_t color;
    double width, minX, minY, maxX, maxY;
    bool filled, closed;
    std::vector<Point> points;
    std::vector<int> rings;
};
struct Node { double a,b,c,d; int begin,end,left=-1,right=-1; };
struct Scene {
    std::vector<Primitive> items;
    std::vector<int> order;
    std::vector<Node> nodes;
    bool indexed=false;
    int activeLayer=-1, pourMode=0;
    double pourOpacity=0.25;
    int pickMask=31;
    std::vector<double> layerOpacity;
    std::vector<int> highlightedObjects;
    std::vector<int> layerKinds;
    std::vector<uint8_t> objectVisibility;
};

static int buildNode(Scene& s,int begin,int end) {
    Node n{1e300,1e300,-1e300,-1e300,begin,end};
    for(int k=begin;k<end;++k) {
        const auto& q=s.items[s.order[k]];
        double m=q.width/2;
        n.a=std::min(n.a,q.minX-m);n.b=std::min(n.b,q.minY-m);
        n.c=std::max(n.c,q.maxX+m);n.d=std::max(n.d,q.maxY+m);
    }
    int index=int(s.nodes.size()); s.nodes.push_back(n);
    if(end-begin>16) {
        bool x=(n.c-n.a)>(n.d-n.b);int mid=(begin+end)/2;
        std::nth_element(s.order.begin()+begin,s.order.begin()+mid,s.order.begin()+end,[&](int a,int b){
            const auto& p=s.items[a];const auto& q=s.items[b];
            return x ? p.minX+p.maxX<q.minX+q.maxX : p.minY+p.maxY<q.minY+q.maxY;
        });
        int left=buildNode(s,begin,mid),right=buildNode(s,mid,end);
        s.nodes[index].left=left;s.nodes[index].right=right;
    }
    return index;
}

static void queryNode(const Scene& s,int node,double a,double b,double c,double d,std::vector<int>& result) {
    const auto& n=s.nodes[node];
    if(n.c<a || n.a>c || n.d<b || n.b>d) return;
    if(n.left<0) {for(int k=n.begin;k<n.end;++k) result.push_back(s.order[k]);}
    else {queryNode(s,n.left,a,b,c,d,result);queryNode(s,n.right,a,b,c,d,result);}
}

static std::vector<int> candidates(const Scene& s,double a,double b,double c,double d) {
    std::vector<int> result;
    if(s.indexed && !s.nodes.empty()) queryNode(s,0,a,b,c,d,result);
    else if(!s.indexed) for(int i=0;i<int(s.items.size());++i) result.push_back(i);
    return result;
}

static double segmentDistance(Point p, Point a, Point b) {
    const double dx = b.x-a.x, dy = b.y-a.y, denom = dx*dx+dy*dy;
    const double t = denom > 0 ? std::clamp(((p.x-a.x)*dx+(p.y-a.y)*dy)/denom, 0.0, 1.0) : 0;
    return std::hypot(p.x-a.x-t*dx, p.y-a.y-t*dy);
}

static bool inside(const Primitive& q, Point p) {
    bool result = false;
    for (size_t r = 0; r+1 < q.rings.size(); ++r) {
        int begin = q.rings[r], end = q.rings[r+1];
        for (int i = begin, j = end-1; i < end; j = i++) {
            const auto a = q.points[i], b = q.points[j];
            if ((a.y > p.y) != (b.y > p.y) &&
                p.x < (b.x-a.x)*(p.y-a.y)/(b.y-a.y)+a.x) result = !result;
        }
    }
    return result;
}

static void blend(uint32_t& pixel, uint32_t color, double coverage = 1) {
    const unsigned alpha = unsigned((color >> 24)*std::clamp(coverage, 0.0, 1.0));
    const unsigned inv = 255-alpha;
    const auto channel = [&](int shift) {
        return ((((color >> shift)&255)*alpha + ((pixel >> shift)&255)*inv+127)/255) << shift;
    };
    pixel = 0xff000000 | channel(16) | channel(8) | channel(0);
}

static void stroke(uint32_t* pixels, int w, int h, Point a, Point b, double radius, uint32_t color) {
    // Clamp in floating point BEFORE narrowing: far-offscreen endpoints at
    // high zoom can exceed int32 even though the viewport itself is small.
    const int x0 = int(std::clamp(std::floor(std::min(a.x,b.x)-radius-1),0.0,double(w)));
    const int x1 = int(std::clamp(std::ceil(std::max(a.x,b.x)+radius+1),-1.0,double(w-1)));
    const int y0 = int(std::clamp(std::floor(std::min(a.y,b.y)-radius-1),0.0,double(h)));
    const int y1 = int(std::clamp(std::ceil(std::max(a.y,b.y)+radius+1),-1.0,double(h-1)));
    for (int y=y0; y<=y1; ++y) {
        // Restrict each scanline to the local capsule, not the entire diagonal
        // bounding rectangle (critical for long tracks at close zoom).
        double dy=b.y-a.y,dx=b.x-a.x,r=radius+.5;
        int begin=x0,end=x1;
        if(std::abs(dy)>1e-12){
            double t0=std::clamp((y+.5-r-a.y)/dy,0.0,1.0);
            double t1=std::clamp((y+.5+r-a.y)/dy,0.0,1.0);
            double left=std::min(a.x+t0*dx,a.x+t1*dx)-r;
            double right=std::max(a.x+t0*dx,a.x+t1*dx)+r;
            begin=std::max(begin,int(std::clamp(std::floor(left),0.0,double(w))));
            end=std::min(end,int(std::clamp(std::ceil(right),-1.0,double(w-1))));
        }
        for(int x=begin;x<=end;++x){
            double coverage=radius+.5-segmentDistance({x+.5,y+.5},a,b);
            if(coverage>0)blend(pixels[y*w+x],color,coverage);
        }
    }
}

API int vb_version() { return 6; }
API void* vb_create() { try { return new Scene; } catch (...) { return nullptr; } }
API void vb_destroy(void* scene) { delete static_cast<Scene*>(scene); }
API void vb_clear(void* scene) { if (scene) {
    auto& s=*static_cast<Scene*>(scene);s.items.clear();s.order.clear();s.nodes.clear();s.layerOpacity.clear();s.highlightedObjects.clear();s.layerKinds.clear();s.objectVisibility.clear();s.indexed=false;
} }
API int vb_finalize(void* scene) {
    if(!scene) return 0;
    try {auto& s=*static_cast<Scene*>(scene);s.order.clear();s.nodes.clear();
        for(int i=0;i<int(s.items.size());++i)s.order.push_back(i);
        if(!s.order.empty())buildNode(s,0,int(s.order.size()));
        s.indexed=true;return 1;
    }catch(...){return 0;}
}
API void vb_style(void* scene,int activeLayer,int pourMode,double opacity) {
    if(!scene)return;auto& s=*static_cast<Scene*>(scene);
    s.activeLayer=activeLayer;s.pourMode=std::clamp(pourMode,0,2);s.pourOpacity=std::clamp(opacity,0.0,1.0);
}
API void vb_recolor(void* scene,int layer,uint32_t rgb) {
    if(!scene)return;
    for(auto& q:static_cast<Scene*>(scene)->items)if(q.layer==layer)q.color=(q.color&0xff000000)|(rgb&0xffffff);
}
API void vb_layer_opacity(void* scene,int layer,double opacity) {
    if(!scene || layer<0 || layer>=4096 || !std::isfinite(opacity))return;
    auto& values=static_cast<Scene*>(scene)->layerOpacity;
    if(size_t(layer)>=values.size())values.resize(size_t(layer)+1,1.0);
    values[layer]=std::clamp(opacity,0.0,1.0);
}
API void vb_layer_kinds(void* scene,int layer,int mask) {
    if(!scene || layer<0 || layer>=4096)return;
    auto& values=static_cast<Scene*>(scene)->layerKinds;
    if(size_t(layer)>=values.size())values.resize(size_t(layer)+1,255);
    values[layer]=mask&255;
}
static bool typeVisible(const Scene& scene,const Primitive& q) {
    if(q.object>=0 && size_t(q.object)<scene.objectVisibility.size() && !scene.objectVisibility[q.object])return false;
    return q.layer<0 || size_t(q.layer)>=scene.layerKinds.size() || (scene.layerKinds[q.layer]&(1<<q.type));
}
API void vb_object_visibility(void* scene,const uint8_t* visible,int count) {
    if(!scene || count<0 || count>2000000 || (count && !visible))return;
    auto& values=static_cast<Scene*>(scene)->objectVisibility;
    values.clear();if(count)values.assign(visible,visible+count);
}
API void vb_highlight_objects(void* scene,const int* objects,int count) {
    if(!scene || count<0 || count>1000000 || (count && !objects))return;
    auto& values=static_cast<Scene*>(scene)->highlightedObjects;
    values.clear();
    if(count)values.assign(objects,objects+count);
    std::sort(values.begin(),values.end());
}
static double layerOpacity(const Scene& scene,int layer) {
    return layer>=0 && size_t(layer)<scene.layerOpacity.size() ? scene.layerOpacity[layer] : 1.0;
}
API void vb_pick_filter(void* scene,int mask) {
    if(scene)static_cast<Scene*>(scene)->pickMask=mask&31;
}

API int vb_add(void* scene, int object, int layer, int net, int priority, int type,
               uint32_t color, double width, int filled, int closed,
               const double* xy, int count, const int* offsets, int ringCount) {
    if (!scene || !xy || !offsets || type<0 || type>7 || count<2 || count>1000000 || ringCount<1 ||
        ringCount>count || offsets[0]!=0 || offsets[ringCount]!=count || !std::isfinite(width) || width<0)
        return 0;
    try {
        Primitive q{};
        q.object=object; q.layer=layer; q.net=net; q.priority=priority;q.type=type;
        q.color=color; q.width=width; q.filled=filled; q.closed=closed;
        q.minX=q.minY=std::numeric_limits<double>::infinity();
        q.maxX=q.maxY=-std::numeric_limits<double>::infinity();
        for (int i=0; i<count; ++i) {
            Point p{xy[2*i],xy[2*i+1]};
            if (!std::isfinite(p.x) || !std::isfinite(p.y) || std::abs(p.x)>1e6 || std::abs(p.y)>1e6) return 0;
            q.points.push_back(p);
            q.minX=std::min(q.minX,p.x); q.maxX=std::max(q.maxX,p.x);
            q.minY=std::min(q.minY,p.y); q.maxY=std::max(q.maxY,p.y);
        }
        for (int i=0; i<=ringCount; ++i) {
            if (offsets[i]<0 || offsets[i]>count || (i && offsets[i]<=offsets[i-1])) return 0;
            q.rings.push_back(offsets[i]);
        }
        auto& s=*static_cast<Scene*>(scene);s.items.push_back(std::move(q));s.indexed=false;
        return 1;
    } catch (...) { return 0; }
}

API int vb_render(void* scene, uint32_t* pixels, int w, int h, double scale,
                  double cx, double cy, const uint8_t* visible, int layerCount,
                  int selected, int highlight, int grid) {
    if (!scene || !pixels || !visible || w<1 || h<1 || w>16384 || h>16384 ||
        !std::isfinite(scale) || scale<=0 || scale>1e5 || !std::isfinite(cx) || !std::isfinite(cy)) return 0;
    try {
        std::fill(pixels,pixels+size_t(w)*h,0xff101923);
        const auto transform = [&](Point p) { return Point{(p.x-cx)*scale+w*.5,(cy-p.y)*scale+h*.5}; };
        if (grid) {
            double spacing = std::pow(10.0, std::floor(std::log10(32.0/scale)));
            while (spacing*scale<22) spacing*=2;
            double left=cx-w/(2*scale), top=cy+h/(2*scale);
            for (double x=std::ceil(left/spacing)*spacing; x<left+w/scale; x+=spacing) {
                int sx=int(transform({x,0}).x);
                for (double y=std::floor(top/spacing)*spacing; y>top-h/scale; y-=spacing) {
                    int sy=int(transform({0,y}).y);
                    if (sx>=0 && sx<w && sy>=0 && sy<h) pixels[sy*w+sx]=0xff2b3b49;
                }
            }
        }
        std::vector<Point> points;
        std::vector<double> crossings;
        auto& sceneRef=*static_cast<Scene*>(scene);
        auto indices=candidates(sceneRef,cx-w/(2*scale)-2/scale,cy-h/(2*scale)-2/scale,
                                cx+w/(2*scale)+2/scale,cy+h/(2*scale)+2/scale);
        // Preserve stable draw order from geometry upload; active layer on top.
        std::sort(indices.begin(),indices.end(),[&](int a,int b){
            bool aa=sceneRef.items[a].layer==sceneRef.activeLayer,bb=sceneRef.items[b].layer==sceneRef.activeLayer;
            return aa!=bb ? aa<bb : a<b;
        });
        for (int primitiveIndex:indices) {
            const auto& q=sceneRef.items[primitiveIndex];
            if (q.layer<0 || q.layer>=layerCount || !visible[q.layer]) continue;
            if(!typeVisible(sceneRef,q))continue;
            if(q.priority==0 && sceneRef.pourMode==2)continue;
            const double margin=q.width/2+2/scale;
            if (q.maxX+margin<cx-w/(2*scale) || q.minX-margin>cx+w/(2*scale) ||
                q.maxY+margin<cy-h/(2*scale) || q.minY-margin>cy+h/(2*scale)) continue;
            uint32_t color=q.color;
            if(q.priority==0)color=(color&0xffffff)|(uint32_t(sceneRef.pourOpacity*255)<<24);
            if (highlight>=0) {
                if (q.net==highlight) color=0xffffdb70;
                else color=(color&0x00ffffff)|0x38000000;
            }
            if (q.object==selected || std::binary_search(sceneRef.highlightedObjects.begin(),sceneRef.highlightedObjects.end(),q.object)) color=0xffecf9ff;
            color=(color&0xffffff)|(uint32_t((color>>24)*layerOpacity(sceneRef,q.layer))<<24);
            if(!(color>>24))continue;
            points.clear();
            for (auto p:q.points) points.push_back(transform(p));
            bool filled=q.filled && !(q.priority==0 && sceneRef.pourMode==1);
            if (filled) {
                int y0=int(std::clamp(std::floor((cy-q.maxY)*scale+h*.5),0.0,double(h)));
                int y1=int(std::clamp(std::ceil((cy-q.minY)*scale+h*.5),-1.0,double(h-1)));
                struct Edge{int end;double x,step;};
                std::vector<std::vector<Edge>> buckets(static_cast<size_t>(h));
                // Active edge scan conversion: each row visits only crossing
                // edges, not every vertex of a production pour with thousands of voids.
                for(size_t r=0;r+1<q.rings.size();++r){
                    int begin=q.rings[r],end=q.rings[r+1];
                    for(int i=begin,j=end-1;i<end;j=i++){
                        Point a=points[i],b=points[j];if(a.y==b.y)continue;
                        if(a.y>b.y)std::swap(a,b);
                        int first=int(std::clamp(std::ceil(a.y-.5),0.0,double(h)));
                        int last=int(std::clamp(std::ceil(b.y-.5),0.0,double(h)));
                        if(first>=last)continue;
                        double step=(b.x-a.x)/(b.y-a.y);
                        buckets[first].push_back({last,a.x+(first+.5-a.y)*step,step});
                    }
                }
                std::vector<Edge> active;
                for (int y=y0; y<=y1; ++y) {
                    crossings.clear();
                    active.erase(std::remove_if(active.begin(),active.end(),[&](const Edge& e){return y>=e.end;}),active.end());
                    active.insert(active.end(),buckets[y].begin(),buckets[y].end());
                    for(auto& edge:active){crossings.push_back(edge.x);edge.x+=edge.step;}
                    std::sort(crossings.begin(),crossings.end());
                    for (size_t i=0;i+1<crossings.size();i+=2) {
                        int x0=int(std::clamp(std::ceil(crossings[i]-.5),0.0,double(w)));
                        int x1=int(std::clamp(std::floor(crossings[i+1]-.5),-1.0,double(w-1)));
                        for (int x=x0;x<=x1;++x) blend(pixels[y*w+x],color);
                    }
                }
            }
            if (!filled || q.object==selected) {
                double radius=std::max(.65,q.width*scale/2);
                for (size_t r=0;r+1<q.rings.size();++r) {
                    int begin=q.rings[r],end=q.rings[r+1];
                    for (int i=begin+1;i<end;++i) stroke(pixels,w,h,points[i-1],points[i],radius,color);
                    if (q.closed && end-begin>2) stroke(pixels,w,h,points[end-1],points[begin],radius,color);
                }
            }
        }
        return 1;
    } catch (...) { return 0; }
}

static std::vector<int> pickIndices(const Scene& s,double x,double y,double tolerance,
                                  const uint8_t* visible,int layerCount) {
    std::vector<int> hits;
    for(int index:candidates(s,x-tolerance,y-tolerance,x+tolerance,y+tolerance)) {
        const auto& q=s.items[index];
        if(!(s.pickMask&(1<<q.priority)))continue;
        if (q.layer<0 || q.layer>=layerCount || !visible[q.layer]) continue;
        if(!typeVisible(s,q))continue;
        if(layerOpacity(s,q.layer)<=0)continue;
        if(q.priority==0 && s.pourMode==2)continue;
        double margin=tolerance+q.width/2;
        if (x<q.minX-margin || x>q.maxX+margin || y<q.minY-margin || y>q.maxY+margin) continue;
        // Component outlines are not filled visually, but their interiors are selectable.
        bool hit=(q.filled || q.priority==1) && inside(q,{x,y});
        for (size_t r=0;!hit && r+1<q.rings.size();++r) {
            int begin=q.rings[r],end=q.rings[r+1];
            for (int i=begin+1;!hit && i<end;++i)
                hit=segmentDistance({x,y},q.points[i-1],q.points[i])<=margin;
            if (!hit && q.closed) hit=segmentDistance({x,y},q.points[end-1],q.points[begin])<=margin;
        }
        if(hit)hits.push_back(index);
    }
    std::sort(hits.begin(),hits.end(),[&](int a,int b){
        const auto& p=s.items[a];const auto& q=s.items[b];
        bool pa=p.layer==s.activeLayer,qa=q.layer==s.activeLayer;
        if(pa!=qa)return pa>qa;
        if(p.priority!=q.priority)return p.priority>q.priority;
        double ap=(p.maxX-p.minX)*(p.maxY-p.minY),aq=(q.maxX-q.minX)*(q.maxY-q.minY);
        return ap!=aq ? ap<aq : p.object>q.object;
    });
    return hits;
}

API int vb_pick_many(void* scene,double x,double y,double tolerance,
                     const uint8_t* visible,int layerCount,int* output,int capacity) {
    if(!scene || !visible || !output || capacity<1 || !std::isfinite(x) ||
       !std::isfinite(y) || !std::isfinite(tolerance) || tolerance<0)return 0;
    try{
        const auto& s=*static_cast<Scene*>(scene);
        auto hits=pickIndices(s,x,y,tolerance,visible,layerCount);
        std::vector<int> unique;
        for(int i:hits){int object=s.items[i].object;
            if(std::find(unique.begin(),unique.end(),object)==unique.end())unique.push_back(object);
            if(int(unique.size())>=capacity)break;
        }
        std::copy(unique.begin(),unique.end(),output);return int(unique.size());
    }catch(...){return 0;}
}

API int vb_pick(void* scene,double x,double y,double tolerance,
                const uint8_t* visible,int layerCount) {
    if(!scene || !visible || !std::isfinite(x) || !std::isfinite(y) ||
       !std::isfinite(tolerance) || tolerance<0)return -1;
    try{const auto& s=*static_cast<Scene*>(scene);auto hits=pickIndices(s,x,y,tolerance,visible,layerCount);
        return hits.empty() ? -1:s.items[hits[0]].object;
    }catch(...){return -1;}
}
