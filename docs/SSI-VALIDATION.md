# Experimental 3DHISTECH SSI v1 adapter
Official public OpenAPI discovered on the older manufacturer page:
https://partners.3dhistech.com/research/simpleslideinterface/
Specification: https://nextcloud.3dhistech.com/s/2YTeK5LYSFxWL3C/download/SimpleSlideInterface.OpenAPI.json
Downloads: https://partners.3dhistech.com/software-downloads/
Research SSI 1.2 RX is offered there; actual local write rights and coordinate semantics must be verified with the installed service. The integration variant may require written permission. No installer redistribution, no license bypass.
Implemented documented common/version, slide/open/local (readonly query), base_properties, annotations GET/POST, close endpoints. Official POST requires Caption/Description/LineColor; IDs assigned by service. Vendor properties now read by generic GeoJSON importer. Only explicit local loopback HTTP, no proxies or redirects, no credentials or remote operations. Requires user-installed running SSI; no default port guessed.
Read-only:
    python -m bioslide.ssi --url http://127.0.0.1:PORT read "D:/slide.mrxs" "D:/slide-history.geojson"
Import exported GeoJSON in BioSlide and verify positions against CaseViewer. Dimensions do not prove coordinate alignment.
Write to a NEW copy only, after confirming source coordinate relation and closing other viewers:
    python -m bioslide.ssi --url http://127.0.0.1:PORT write-copy "D:/slide.mrxs" "D:/slide.bioslide-rois.json" "D:/new-copy" --confirm-reviewed-coordinates
Requires exact source archive path, main-file size/mtime and SSI width/height match. Copies MRXS and same-name directory; unusual external sidecars not supported. New native ROIs only; historical exclusion boxes not inserted. Group in caption, note and stable ID marker in description. No delete/update, no retries on POST. Before/after GeoJSON, request, GUID receipt and verification JSON saved inside copy directory. Reopen copy readonly, compare previous annotations and new GUIDs, vertex geometry modulo rotation of point order/reversal and exact vendor properties. Default max vertex discrepancy 1 source px for report; manual CaseViewer check remains mandatory. Marked already-inserted exact matches skipped; conflicting ID/identical geometry rejected. On failure copy retained, original not written. Does not provide live vendor sync or guarantee persistence on real SSI. Tests use fake service only; no actual SSI installed or real vendor-write result available.
SaiViewer: public software information found but no documented import/write API or sample format, no proprietary format writes. No GUI write button yet. Generic GeoJSON/portable backup remain available. 
