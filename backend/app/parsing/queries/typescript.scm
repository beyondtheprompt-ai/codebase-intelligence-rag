; Roadmap 2.2 - TypeScript definition and import capture.
;
; Shared by the `typescript` and `tsx` grammars, so every node type named here
; must exist in both.
;
; `export` is a parent `export_statement` rather than part of the declaration,
; so the parser widens spans upward the same way it does for Python decorators -
; otherwise a chunk would start at `class Widget` and drop the `export`.

(import_statement) @import

(class_declaration) @class
(abstract_class_declaration) @class

(interface_declaration) @interface

(enum_declaration) @enum

(function_declaration) @function
(generator_function_declaration) @function

(method_definition) @method
(method_signature) @method
(abstract_method_signature) @method

; const handler = (req) => { ... } - an arrow or function expression bound to a
; name is a definition in every way that matters for retrieval. The name lives on
; the declarator, not the declaration, so it is captured separately and matched
; back by containment.
(lexical_declaration
  (variable_declarator
    name: (identifier) @function.name
    value: [
      (arrow_function)
      (function_expression)
      (generator_function)
    ])) @function

(variable_declaration
  (variable_declarator
    name: (identifier) @function.name
    value: [
      (arrow_function)
      (function_expression)
      (generator_function)
    ])) @function

; Callable references only; cross-file resolution is a separate step.
(call_expression) @call
