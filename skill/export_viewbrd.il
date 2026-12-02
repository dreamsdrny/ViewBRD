; ViewBRD Allegro read-only export bridge, prototype v0.1.
; Does not create/delete/move database objects or save the design.
; Requires Allegro PCB Editor with AXL SKILL. See skill/README.md.
; Load: skill load("D:/Evan/View-Brd/skill/export_viewbrd.il")
; Run:  skill vbExport("D:/example.brd.pcb.json")

procedure(vbString(port value)
  let((text ch i)
    text = if(value then value else "")
    fprintf(port "\"")
    for(i 1 strlen(text)
      ch = substring(text i 1)
      cond(
        (ch == "\"" fprintf(port "\\\""))
        (ch == "\\" fprintf(port "\\\\"))
        (ch == "\n" fprintf(port "\\n"))
        (ch == "\r" fprintf(port "\\r"))
        (ch == "\t" fprintf(port "\\t"))
        (t fprintf(port "%s" ch))
      )
    )
    fprintf(port "\"")
  )
)

procedure(vbWarn(message)
  unless(member(message _vbWarnings)
    _vbWarnings = cons(message _vbWarnings)
  )
)

procedure(vbMM(number)
  if(number then number * _vbScale else 0.0)
)

procedure(vbNet(object)
  if(object->net then object->net->name else "")
)

procedure(vbPoints(port points)
  let((first)
    first = t
    fprintf(port "[")
    foreach(point points
      unless(first fprintf(port ","))
      first = nil
      fprintf(port "[%.9f,%.9f]" vbMM(car(point)) vbMM(cadr(point)))
    )
    fprintf(port "]")
  )
)

; Portable atan2 implemented with core SKILL atan (radians).
procedure(vbAngle(x y)
  cond(
    (x > 0 atan(y / x))
    (x < 0 if(y >= 0 then atan(y / x) + 3.141592653589793 else atan(y / x) - 3.141592653589793))
    (y > 0 1.570796326794897)
    (y < 0 -1.570796326794897)
    (t 0.0)
  )
)

procedure(vbSegmentPoints(segment)
  let((ends a b center start stop sweep count points radius angle i)
    ends = segment->startEnd
    if(length(ends) >= 2 then
      a = car(ends)
      b = cadr(ends)
      if(segment->objType == "arc" then
        center = segment->xy
        radius = segment->radius
        if(center && radius then
          start = vbAngle(car(a)-car(center) cadr(a)-cadr(center))
          stop = vbAngle(car(b)-car(center) cadr(b)-cadr(center))
          sweep = stop-start
          if(segment->isClockwise then
            while(sweep >= 0 sweep = sweep - 6.283185307179586)
          else
            while(sweep <= 0 sweep = sweep + 6.283185307179586)
          )
          count = max(8 min(4096 ceiling(abs(sweep) * vbMM(radius) / 0.02)))
          points = nil
          for(i 0 count
            angle = start + sweep * i / count
            points = cons(list(car(center)+radius*cos(angle) cadr(center)+radius*sin(angle)) points)
          )
          reverse(points)
        else
          vbWarn("Arc with missing center/radius was omitted.")
          nil
        )
      else
        list(a b)
      )
    else
      nil
    )
  )
)

procedure(vbContour(polygon)
  prog((points part lastPoint vertices curved)
    points = nil
    foreach(segment polygon->segments
      part = vbSegmentPoints(segment)
      unless(part
        vbWarn("Unreadable polygon segment: complete contour omitted.")
        return(nil)
      )
      when(part
        if(points then
          lastPoint = car(last(points))
          when(axlDistance(lastPoint car(last(part))) < axlDistance(lastPoint car(part))
            part = reverse(part)
          )
          if(axlDistance(lastPoint car(part)) * _vbScale < 0.001 then
            points = append(points cdr(part))
          else
            vbWarn("Disconnected polygon segments: polygon omitted rather than inventing copper.")
            return(nil)
          )
        else
          points = part
        )
      )
    )
    when(points && axlDistance(car(points) car(last(points))) * _vbScale > 0.001
      vbWarn("Open polygon boundary: contour omitted rather than auto-closing unknown geometry.")
      return(nil)
    )
    unless(points
      ; Some versions expose only vertices. Curved vertices are NOT converted
      ; into straight edges silently; omit those contours and report the loss.
      vertices = polygon->vertices
      curved = nil
      foreach(vertex vertices
        when(cadr(vertex) && cadr(vertex) != 0 curved = t)
        points = cons(car(vertex) points)
      )
      points = reverse(points)
      when(curved
        vbWarn("Curved polygon has no segment dbids; contour omitted. Version adapter required.")
        points = nil
      )
    )
    return(points)
  )
)

procedure(vbBegin(kind layer net)
  unless(_vbFirst fprintf(_vbPort ",\n"))
  _vbFirst = nil
  _vbId = _vbId+1
  fprintf(_vbPort "{\"id\":\"axl-%d\",\"kind\":" _vbId)
  vbString(_vbPort kind)
  fprintf(_vbPort ",\"layer\":")
  vbString(_vbPort layer)
  fprintf(_vbPort ",\"net\":")
  vbString(_vbPort net)
)

procedure(vbPolygon(object layer kind)
  let((attempt polygons points holes holePoints ok)
    attempt = errset(axlPolyFromDB(object ?layer layer ?padType "REGULAR" ?holes t) t)
    if(attempt then
      polygons = car(attempt)
      foreach(polygon polygons
        points = vbContour(polygon)
        holes = nil
        ok = length(points) >= 3
        foreach(hole polygon->holes
          holePoints = vbContour(hole)
          if(length(holePoints) >= 3 then
            holes = cons(holePoints holes)
          else
            ok = nil
            vbWarn("A polygon with an unreadable hole was omitted to avoid showing false copper.")
          )
        )
        when(ok
          vbBegin(kind layer vbNet(object))
          fprintf(_vbPort ",\"points\":")
          when(kind == "outline" points = append(points list(car(points))))
          vbPoints(_vbPort points)
          fprintf(_vbPort ",\"holes\":[")
          let((firstHole)
            firstHole = t
            foreach(ring holes
              unless(firstHole fprintf(_vbPort ","))
              firstHole = nil
              vbPoints(_vbPort ring)
            )
          )
          fprintf(_vbPort "]")
          when(kind == "outline" fprintf(_vbPort ",\"width\":0.12"))
          when(kind == "pad" || kind == "via"
            fprintf(_vbPort ",\"x\":%.9f,\"y\":%.9f,\"rotation\":%.6f"
              vbMM(car(object->xy)) vbMM(cadr(object->xy)) (object->rotation || 0.0))
            fprintf(_vbPort ",\"width\":%.9f,\"height\":%.9f"
              vbMM(car(cadr(polygon->bBox))-car(car(polygon->bBox)))
              vbMM(cadr(cadr(polygon->bBox))-cadr(car(polygon->bBox))))
            ; Actual contour is world-coordinate; width/height above are AABB.
            fprintf(_vbPort ",\"properties\":{\"dimensions\":\"world AABB; contour is authoritative\",\"padstack\":")
            vbString(_vbPort object->name)
            fprintf(_vbPort "}")
            when(object->definition
              let((definition diameter offset)
                definition = object->definition
                diameter = definition->drillDiameter
                offset = definition->drillOffset
                if(diameter && diameter > 0 &&
                   abs((definition->drillSizeWidth || diameter)-diameter) < 0.0001 &&
                   abs((definition->drillSizeHeight || diameter)-diameter) < 0.0001 &&
                   (!offset || (car(offset) == 0 && cadr(offset) == 0)) then
                  fprintf(_vbPort ",\"drill\":%.9f" vbMM(diameter))
                else
                  when(diameter && diameter > 0 vbWarn("Offset/slot drill not displayed; padstack adapter required."))
                )
              )
            )
            when(object->objType == "pin"
              fprintf(_vbPort ",\"pin\":")
              vbString(_vbPort object->number)
              fprintf(_vbPort ",\"refdes\":")
              vbString(_vbPort if(object->component then object->component->name else ""))
            )
          )
          fprintf(_vbPort "}")
        )
      )
    else
      vbWarn("axlPolyFromDB failed on some objects; see Allegro command window.")
    )
  )
)

procedure(vbVisit(object)
  let((kind layer points)
    unless(_vbSeen[object]
      _vbSeen[object] = t
      kind = object->objType
      layer = object->layer
      cond(
        (kind == "path"
          foreach(segment object->segments vbVisit(segment)))
        ((kind == "line" || kind == "arc") && member(layer _vbLayers)
          points = vbSegmentPoints(object)
          when(length(points) >= 2
            vbBegin(if(member(layer _vbCopper) then "track" else
              if(member(layer _vbOutline) then "outline" else "silk")) layer vbNet(object))
            fprintf(_vbPort ",\"width\":%.9f,\"points\":" vbMM(object->width))
            vbPoints(_vbPort points)
            fprintf(_vbPort "}")
          ))
        ((kind == "shape" || kind == "polygon") && member(layer _vbLayers)
          unless(object->shapeIsBoundary
            vbPolygon(object layer if(member(layer _vbOutline) then "outline" else "polygon"))))
        (kind == "pin" || kind == "via"
          when(object->xy
            foreach(copperLayer _vbCopper
              vbPolygon(object copperLayer if(kind == "pin" then "pad" else "via")))))
        (kind == "text" && member(layer _vbLayers)
          vbBegin("text" layer "")
          fprintf(_vbPort ",\"x\":%.9f,\"y\":%.9f,\"text\":" vbMM(car(object->xy)) vbMM(cadr(object->xy)))
          vbString(_vbPort object->text)
          fprintf(_vbPort "}"))
      )
    )
  )
)

procedure(vbComponent(symbol)
  let((bbox a b layer)
    bbox = symbol->bBox
    when(bbox && symbol->refdes
      a = car(bbox)
      b = cadr(bbox)
      layer = if(symbol->isMirrored then "COMPONENT_BOTTOM" else "COMPONENT_TOP")
      vbBegin("component" layer "")
      fprintf(_vbPort ",\"x\":%.9f,\"y\":%.9f,\"width\":%.9f,\"height\":%.9f,\"rotation\":%.6f"
        vbMM(car(symbol->xy)) vbMM(cadr(symbol->xy)) vbMM(car(b)-car(a)) vbMM(cadr(b)-cadr(a))
        (symbol->rotation || 0.0))
      fprintf(_vbPort ",\"points\":")
      vbPoints(_vbPort list(a list(car(b) cadr(a)) b list(car(a) cadr(b))))
      fprintf(_vbPort ",\"refdes\":")
      vbString(_vbPort symbol->refdes)
      fprintf(_vbPort ",\"package\":")
      vbString(_vbPort symbol->name)
      fprintf(_vbPort ",\"properties\":{\"body\":\"symbol bounding box approximation\"}}")
    )
  )
)

procedure(vbWriteDesign(design)
  let((firstLayer colors index color layerKind result)
    _vbCopper = foreach(mapcar subclass axlSubclassRoute(?field 'isEtch) strcat("ETCH/" subclass))
    _vbOutline = list("BOARD GEOMETRY/DESIGN_OUTLINE" "BOARD GEOMETRY/OUTLINE")
    _vbLayers = append(_vbCopper _vbOutline list("PACKAGE GEOMETRY/SILKSCREEN_TOP" "PACKAGE GEOMETRY/SILKSCREEN_BOTTOM"))
    fprintf(_vbPort "{\"schema\":\"viewbrd-1\",\"units\":\"mm\",\"name\":")
    vbString(_vbPort design->name || "Allegro export")
    fprintf(_vbPort ",\"source\":\"Allegro AXL SKILL export (prototype)\",\"layers\":[")
    firstLayer = t
    colors = list("#f47778" "#c6a961" "#a38fe8" "#60a5ed" "#64cdb0")
    index = 0
    foreach(layer append(_vbLayers list("COMPONENT_TOP" "COMPONENT_BOTTOM"))
      unless(firstLayer fprintf(_vbPort ","))
      firstLayer = nil
      color = nth(mod(index length(colors)) colors)
      index = index+1
      layerKind = if(member(layer _vbCopper) then "copper" else if(member(layer _vbOutline) then "outline" else "technical"))
      fprintf(_vbPort "{\"id\":") vbString(_vbPort layer)
      fprintf(_vbPort ",\"name\":") vbString(_vbPort layer)
      fprintf(_vbPort ",\"kind\":") vbString(_vbPort layerKind)
      fprintf(_vbPort ",\"color\":") vbString(_vbPort color)
      fprintf(_vbPort "}")
    )
    fprintf(_vbPort "],\"objects\":[\n")
    foreach(symbol design->symbols
      vbComponent(symbol)
      foreach(pin symbol->pins vbVisit(pin))
      foreach(figure symbol->children vbVisit(figure))
    )
    foreach(net design->nets
      foreach(branch net->branches
        foreach(figure branch->children vbVisit(figure))
      )
    )
    foreach(layer _vbLayers
      result = errset(axlDBGetShapes(layer) t)
      when(result foreach(shape car(result) vbVisit(shape)))
    )
    when(design->designOutline vbVisit(design->designOutline))
    foreach(text design->text vbVisit(text))
    fprintf(_vbPort "],\"warnings\":[")
    let((first)
      first = t
      foreach(message reverse(_vbWarnings)
        unless(first fprintf(_vbPort ","))
        first = nil
        vbString(_vbPort message)
      )
    )
    fprintf(_vbPort "]}\n")
    t
  )
)

procedure(vbExport(filename)
  let((design units result)
    design = axlDBGetDesign()
    unless(design error("Open a BRD in Allegro PCB Editor first.\n"))
    units = car(axlDBGetDesignUnits())
    _vbScale = case(units
      ("mils" 0.0254) ("inches" 25.4) ("microns" 0.001)
      ("millimeters" 1.0) ("centimeters" 10.0)
      (t error("Unsupported design units: %s\n" units))
    )
    _vbPort = outfile(filename)
    unless(_vbPort error("Cannot write output: %s\n" filename))
    _vbFirst = t
    _vbId = 0
    _vbSeen = makeTable('vbSeen nil)
    _vbWarnings = list(
      "Prototype SKILL bridge: verify against original design; not for manufacturing/DFM signoff."
      "Standalone unconnected lines, legacy line-only board outlines and some technical graphics may be missing."
      "Mask/paste apertures and pad thermal/antipad rules are not exported in v0.1."
      "Text orientation and symbol bodies are simplified; arcs are tessellated at nominal 0.02 mm steps."
    )
    result = errset(vbWriteDesign(design) t)
    close(_vbPort)
    _vbPort = nil
    _vbSeen = nil
    if(result then
      printf("ViewBRD: %d objects exported to %s. Check warnings in viewer.\n" _vbId filename)
      t
    else
      printf("ViewBRD FAILED: output is incomplete; do not use %s. See error above.\n" filename)
      nil
    )
  )
)
