//
//  KeyboardViewController.swift
//  SbxlmKeyboard
//
//  Created by morse on 2023/11/16.
//

import HamsterKeyboardKit
import UIKit

class KeyboardViewController: KeyboardInputViewController {
  override func viewDidLoad() {
    MinisInkService.shared.registerFactory { MinisGoogleDigitalInkEngine() }
    super.viewDidLoad()
  }
}
