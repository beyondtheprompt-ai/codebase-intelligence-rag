; Roadmap 2.2 - Python definition and import capture.
;
; Capture names ARE the symbol kinds (see _CAPTURE_KINDS in tree_sitter_parser).
; `function` is refined to `method` afterwards, once containment tells us the
; definition sits inside a class - the Python grammar uses one node type for both.
;
; Decorators are not matched here. A decorated definition is wrapped in a
; `decorated_definition` node, and the parser widens the span to include it, so
; `@property` stays attached to the method it describes.

(import_statement) @import
(import_from_statement) @import
(future_import_statement) @import

(class_definition) @class

(function_definition) @function

; Callable references only; cross-file resolution is a separate step.
(call) @call
